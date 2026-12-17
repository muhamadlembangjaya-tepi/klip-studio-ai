import queue,tempfile,math,time,signal,os,re,uuid,sqlite3,subprocess,threading,json,shutil,sys
from pathlib import Path
from fastapi import FastAPI,UploadFile,File,HTTPException,Request
from fastapi.responses import FileResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from overlay_composer import Logo, compose
from ai_engine.gaming_split import validate_gaming, compose_gaming
import clip_analysis as ca
import asr_engine as asr
import long_analysis as la
from dataclasses import asdict
from font_manager import install_font, MAX_BYTES
from text_composer import TextLayer, prepare_filters, append_text
from pydantic import Field
from render_fallback import RenderCancelled, RenderFailure, run_with_fallback, parse_failure_line, nonencoder_code
ROOT=Path(__file__).resolve().parent; DATA=ROOT/'storage'; DATA.mkdir(exist_ok=True)
for d in ['sources','exports']: (DATA/d).mkdir(exist_ok=True)
app=FastAPI(); lock=threading.Lock(); jobs={}; processes={}; queue_lock=threading.Lock()
def db():
 c=sqlite3.connect(DATA/'local.db'); c.execute('create table if not exists sources(id text primary key,path text,title text,duration real)'); return c
@app.middleware('http')
async def guard(request:Request,call_next):
 if request.headers.get('host','').split(':')[0] not in ('127.0.0.1','localhost') or request.headers.get('origin','') not in ('','http://127.0.0.1:8000','http://localhost:8000') or (request.method=='POST' and request.headers.get('x-klip')!='1'):
  return JSONResponse({'detail':'Permintaan ditolak'},403)
 return await call_next(request)
def probe(p):
 r=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type','-of','json',str(p)],capture_output=True,text=True,check=True); a=json.loads(r.stdout)
 if not any(s['codec_type']=='video' for s in a.get('streams',[])): raise ValueError('Tidak ada stream video')
 return float(a['format']['duration'])
def media_info(p):
 r=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration,size:stream=codec_type,width,height,codec_name','-of','json',str(p)],capture_output=True,text=True,check=True,timeout=30)
 a=json.loads(r.stdout);v=next(x for x in a['streams'] if x['codec_type']=='video')
 return dict(width=v['width'],height=v['height'],codec=v['codec_name'],duration=float(a['format']['duration']),size=int(a['format']['size']),audio=any(x['codec_type']=='audio' for x in a['streams']))
def quality_report(output,source_info,q,c,started):
 m=media_info(output); expected={'9:16':(1080,1920),'1:1':(1080,1080),'16:9':(1920,1080)}.get(q.ratio)
 warnings=[]
 if expected and (m['width'],m['height'])!=expected:warnings.append('Resolusi tidak sesuai')
 if abs(m['duration']-(c.end-c.start))>1:warnings.append('Durasi tidak sesuai')
 if source_info['audio'] and not m['audio']:warnings.append('Audio sumber hilang')
 return dict(**m,source=source_info,elapsed=round(time.monotonic()-started,1),warnings=warnings,start=c.start,end=c.end)
def save_report(name,report):
 with db() as c:
  c.execute('create table if not exists export_reports(name text primary key, report text not null)')
  c.execute('insert or replace into export_reports values(?,?)',(name,json.dumps(report)))
def register(p,title):
 duration=probe(p); i=uuid.uuid4().hex
 with db() as c:c.execute('insert into sources values(?,?,?,?)',(i,str(p),title,duration))
 return dict(id=i,title=title,duration=duration)
def source(i):
 with db() as c:r=c.execute('select path,title,duration from sources where id=?',(i,)).fetchone()
 if not r:raise HTTPException(404,'Video tidak ditemukan')
 return r
@app.get('/api/health')
def health():return {x:bool(shutil.which(x)) for x in ['ffmpeg','ffprobe','deno']}
@app.get('/api/sources')
def sources():
 with db() as c:return [dict(id=r[0],title=r[1],duration=r[2],url=r[3] if r[3].startswith('https://') else None) for r in c.execute('select id,title,duration,path from sources')]
@app.post('/api/import')
def upload(file:UploadFile=File(...)):
 p=DATA/'sources'/(uuid.uuid4().hex+Path(file.filename or 'video.mp4').suffix.lower())
 try:
  with p.open('wb') as f:shutil.copyfileobj(file.file,f)
  return register(p,file.filename)
 except Exception as e:p.unlink(missing_ok=True);raise HTTPException(400,str(e))
@app.get('/api/video/{i}')
def video(i:str):
 p=source(i)[0]
 if p.startswith('https://'):raise HTTPException(400,'Gunakan preview online')
 return FileResponse(p)
class Parse(BaseModel): text:str; duration:float
PAT=r'(?<![\d:])(\d+:\d{2}(?::\d{2})?(?:\.\d{1,3})?)\s*(?:[-–—]|sampai|hingga)\s*(\d+:\d{2}(?::\d{2})?(?:\.\d{1,3})?)(?![\d:])'
def seconds(s):
 a=list(map(float,s.split(':')))
 if a[-1]>=60 or (len(a)==3 and a[1]>=60):raise ValueError('Timecode tidak valid')
 return sum(v*60**i for i,v in enumerate(reversed(a)))
@app.post('/api/parse')
def parse(q:Parse):
 t=q.text; m=re.search('rekomendasi potongan konten',t,re.I)
 if m:t=re.split('catatan strategi',t[m.end():],flags=re.I)[0]
 out=[];errors=[];seen=set()
 for a,b in re.findall(PAT,t,re.I):
  try:
   x,y=seconds(a),seconds(b)
   if not 0<=x<y<=q.duration:raise ValueError('Rentang di luar durasi atau terbalik')
   if (x,y) in seen:raise ValueError('Duplikat')
   seen.add((x,y));out.append(dict(start=x,end=y))
  except ValueError as e:errors.append(f'{a} - {b}: {e}')
 if not out and not errors:errors.append('Tidak ada rentang ditemukan')
 return dict(clips=out,errors=errors)
class Clip(BaseModel):start:float;end:float
class LogoSettings(BaseModel):
 asset_id:str
 x:float=84; y:float=5; size:float=15; opacity:float=90; start:float=0; end:float|None=None

def resolve_logo(settings):
 if settings is None:return None
 if not re.fullmatch(r'[a-f0-9]{32}\.(png|jpg|jpeg)',settings.asset_id):raise ValueError('Logo ID tidak valid')
 p=DATA/'branding'/settings.asset_id
 if not p.is_file():raise ValueError('Logo tidak ditemukan')
 return Logo(str(p),settings.x,settings.y,settings.size,settings.opacity,settings.start,settings.end)

@app.post('/api/branding/logo')
def upload_logo(file:UploadFile=File(...)):
 suffix=Path(file.filename or '').suffix.lower()
 if suffix not in ('.png','.jpg','.jpeg'):raise HTTPException(400,'Gunakan PNG atau JPG/JPEG')
 raw=file.file.read(5*1024*1024+1)
 if not raw:raise HTTPException(400,'File logo kosong')
 if len(raw)>5*1024*1024:raise HTTPException(400,'Ukuran file melebihi 5 MB')
 if not (raw.startswith(b'\x89PNG\r\n\x1a\n') if suffix=='.png' else raw.startswith(b'\xff\xd8\xff')):raise HTTPException(400,'Isi logo tidak sesuai ekstensi')
 folder=DATA/'branding';folder.mkdir(exist_ok=True)
 p=folder/(uuid.uuid4().hex+suffix); out=p; ok=False
 try:
  p.write_bytes(raw)
  result=subprocess.run(['ffprobe','-v','error','-show_entries','stream=codec_name,width,height','-of','json',str(p)],capture_output=True,text=True,check=True,timeout=15)
  streams=json.loads(result.stdout)['streams'];v=streams[0]
  if len(streams)!=1 or v['codec_name']!=('png' if suffix=='.png' else 'mjpeg'):raise HTTPException(400,'Codec logo tidak valid')
  w,h=v['width'],v['height']
  if not (1<=w<=8192 and 1<=h<=8192 and w*h<=40000000):raise HTTPException(400,'Dimensi logo melebihi batas 8192 px atau 40 juta piksel')
  optimized=max(w,h)>4096
  nw,nh=w,h
  if optimized:
   nw=max(1,round(w*4096/max(w,h)));nh=max(1,round(h*4096/max(w,h)))
   out=folder/(uuid.uuid4().hex+'.png')
   subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(p),'-vf',f'scale={nw}:{nh}:flags=lanczos,format=rgba','-frames:v','1','-c:v','png','-threads','1','-update','1',str(out)],capture_output=True,check=True,timeout=60)
  subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(out),'-frames:v','1','-f','null','-'],capture_output=True,check=True,timeout=30)
  ok=True
  return dict(asset_id=out.name,width=nw,height=nh,original_width=w,original_height=h,optimized=optimized,original_bytes=len(raw))
 except HTTPException:raise
 except (subprocess.SubprocessError,ValueError,KeyError,IndexError):raise HTTPException(400,'Gambar rusak atau gagal diproses')
 finally:
  if not ok or out!=p:p.unlink(missing_ok=True)
  if not ok and out!=p:out.unlink(missing_ok=True)

@app.get('/api/branding/logo/{asset_id}')
def get_logo(asset_id:str):
 try:p=resolve_logo(LogoSettings(asset_id=asset_id)).path
 except ValueError:raise HTTPException(404,'Logo tidak ditemukan')
 return FileResponse(p,media_type='image/png' if p.endswith('.png') else 'image/jpeg')

class TextSettings(BaseModel):
 text:str; font_id:str; x:float=50; y:float=75; size:float=5; opacity:float=100; color:str='#ffffff'; outline:int=2; shadow:int=0; background:bool=False; start:float=0; end:float|None=None; align:str='center'
def text_layers(q):
 layers=[TextLayer(**x.model_dump()) for x in q.texts]
 for layer in layers:
  if not (DATA/'fonts'/layer.font_id).is_file():raise ValueError('Font tidak ditemukan')
 return layers
@app.post('/api/fonts')
def upload_font(file:UploadFile=File(...)):
 try:return install_font(DATA/'fonts',file.file.read(MAX_BYTES+1),file.filename or '')
 except ValueError as e:raise HTTPException(400,str(e))
@app.get('/api/fonts')
def list_fonts():
 result=[]
 for p in (DATA/'fonts').glob('*'):
  if re.fullmatch(r'[a-f0-9]{64}\.(ttf|otf)',p.name):
   try:result.append(install_font(DATA/'fonts',p.read_bytes(),p.name))
   except ValueError:continue
 return result
@app.get('/api/fonts/{asset_id}')
def get_font(asset_id:str):
 if not re.fullmatch(r'[a-f0-9]{64}\.(ttf|otf)',asset_id) or not (DATA/'fonts'/asset_id).is_file():raise HTTPException(404,'Font tidak ditemukan')
 return FileResponse(DATA/'fonts'/asset_id)
class Render(BaseModel):source_id:str;clips:list[Clip];ratio:str='original';layout:str='fit';quality:int=2160;style:str="cinematic";encoder:str="auto";performance_mode:str="quality";tracking_mode:str="legacy";face_target:str="largest";gaming:dict|None=None;logo:LogoSettings|None=None;texts:list[TextSettings]=Field(default_factory=list,max_length=10)
def stop_process(proc):
 if proc.poll() is not None:return
 if os.name=='nt':subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],capture_output=True)
 else:
  try:os.killpg(proc.pid,signal.SIGTERM)
  except ProcessLookupError:pass


# SMART_LINK_RELIABILITY_V06041
class RetryableSmartLink(ValueError):
 pass

def check_cancel(i):
 if jobs[i]['cancel']:raise RenderCancelled('Dibatalkan pengguna')

def validation_log(i,message):
 with (DATA/'exports'/f'{i}.log').open('a',encoding='utf-8') as log:
  log.write(message+'\n')

def validation_command(i,args,timeout):
 check_cancel(i)
 proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace',start_new_session=os.name!='nt')
 processes[i]=proc
 deadline=time.monotonic()+timeout
 try:
  while True:
   check_cancel(i)
   if time.monotonic()>=deadline:raise RetryableSmartLink('Timeout validasi stream')
   try:out,err=proc.communicate(timeout=.3);break
   except subprocess.TimeoutExpired:continue
  check_cancel(i)
  if proc.returncode:
   validation_log(i,'STREAM VALIDATION ERROR: '+err[-2000:])
   raise RetryableSmartLink('Stream tidak dapat dibaca (exit '+str(proc.returncode)+')')
  return out
 finally:
  if proc.poll() is None:stop_process(proc)
  try:proc.communicate(timeout=5)
  except subprocess.TimeoutExpired:proc.kill();proc.communicate()
  processes.pop(i,None)

def validate_streams(i,path,expected,require_audio=True,decode=False):
 # Use per-stream duration, not just container duration.
 tol=1.0
 raw=validation_command(i,['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],30)
 try:info=json.loads(raw)
 except ValueError:raise RetryableSmartLink('Metadata stream tidak valid')
 streams=info.get('streams',[])
 selected=[('video',next((s for s in streams if s.get('codec_type')=='video'),None)),
           ('audio',next((s for s in streams if s.get('codec_type')=='audio'),None))]
 def number(value):
  try:
   v=float(value)
   return v if math.isfinite(v) else None
  except (TypeError,ValueError):return None
 container_duration=number(info.get('format',{}).get('duration'))
 if container_duration is None or abs(container_duration-expected)>tol:
  raise RetryableSmartLink('Durasi container tidak sesuai timecode')
 starts=[number(st.get('start_time')) for _,st in selected if st is not None]
 starts=[x for x in starts if x is not None]
 if len(starts)>1 and max(starts)-min(starts)>tol:
  raise RetryableSmartLink('Selisih waktu awal video/audio melebihi 1 detik')
 for kind,stream in selected:
  if stream is None:
   if kind=='video' or require_audio:raise RetryableSmartLink('Stream '+kind+' tidak tersedia')
   continue
  duration=number(stream.get('duration'))
  if duration is not None and abs(duration-expected)>tol:
   raise RetryableSmartLink(f'Durasi {kind} tidak sesuai: {duration:.2f}s / {expected:.2f}s')
  # For MKV/WebM, stream duration may not be reported. Decode instead.
  if decode or duration is None:
   mapping='0:v:0' if kind=='video' else '0:a:0'
   opts=['-an'] if kind=='video' else ['-vn','-af','asetpts=N/SR/TB']
   progress=validation_command(i,['ffmpeg','-hide_banner','-nostdin','-v','error','-xerror','-i',str(path),'-map',mapping,*opts,'-progress','pipe:1','-nostats','-f','null','-'],max(120,min(1800,expected*3+60)))
   values=[int(x)/1e6 for x in re.findall(r'^out_time_us=(\d+)$',progress,re.M)]
   measured=max(values,default=0)
   if abs(measured-expected)>tol:
    raise RetryableSmartLink(f'Durasi decode {kind} tidak sesuai: {measured:.2f}s / {expected:.2f}s')
 validation_log(i,f'STREAM VALIDATION PASS | {expected:.3f}s | audio_required={require_audio} | decode={decode}')

def partial(i,url,c,folder,quality,require_audio=True):
 if not shutil.which('deno'):raise ValueError('Deno tidak ditemukan. Instal Deno dan restart aplikasi.')
 j=jobs[i]
 for attempt in range(1,4):
  check_cancel(i)
  attempt_dir=folder/f'attempt-{attempt}'
  attempt_dir.mkdir()
  validation_log(i,f'SMART LINK ATTEMPT {attempt}/3')
  try:
   path=partial_once(i,url,c,attempt_dir,quality)
   j.update(detail='Memvalidasi video dan audio sumber',progress=0)
   validate_streams(i,path,c.end-c.start,require_audio=require_audio,decode=True)
   check_cancel(i)
   return path
  except RetryableSmartLink as e:
   check_cancel(i)
   validation_log(i,f'SMART LINK ATTEMPT {attempt} FAILED: {e}')
   shutil.rmtree(attempt_dir)
   if attempt==3:raise ValueError(f'Smart Link gagal setelah 3 percobaan: {e}. Coba Full Download atau video lokal.') from e
   j.update(detail=f'Sumber tidak lengkap. Retry {attempt+1}/3 dalam 2 detik',progress=0)
   for _ in range(10):
    check_cancel(i);time.sleep(.2)

def partial_once(i,url,c,folder,quality):
 if not shutil.which('deno'):raise ValueError('Deno tidak ditemukan. Instal Deno dan restart aplikasi.')
 args=[sys.executable,'-u','-m','yt_dlp','--js-runtimes','deno','--ignore-config','--no-playlist','--newline','--progress','--socket-timeout','20','--retries','2','--fragment-retries','2','--download-sections',f'*{c.start:.3f}-{c.end:.3f}','--force-keyframes-at-cuts','-f',f'bv*[height<={quality}]+ba/b[height<={quality}]' if quality>720 else 'bv*[height<=720][vcodec^=avc1]+ba[acodec^=mp4a]/b[height<=720][ext=mp4]','--merge-output-format','mp4','-o',str(folder/'segment.%(ext)s'),'--',url]
 j=jobs[i];j.update(detail='Memulai yt-dlp',elapsed=0,progress=0)
 with (DATA/'exports'/f'{i}.log').open('a',encoding='utf-8') as log:
  proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1,start_new_session=os.name!='nt');processes[i]=proc
  lines=queue.Queue()
  def reader():
   for line in proc.stdout:lines.put(line)
   lines.put(None)
  threading.Thread(target=reader,daemon=True).start()
  start=last=time.monotonic();last_error='';finished=False;transfer_error=False
  try:
   while not finished:
    now=time.monotonic();j['elapsed']=int(now-start)
    if j['cancel']:raise ValueError('Dibatalkan pengguna')
    if now-start>900 or now-last>120:raise RetryableSmartLink('Timeout Smart Link')
    try:line=lines.get(timeout=.3)
    except queue.Empty:continue
    if line is None:finished=True;continue
    last=time.monotonic();log.write(line);log.flush();line=line.strip()
    if line:
     j['detail']=line[-500:]
     if 'error' in line.lower():last_error=line[-500:]
     if re.search(r'error during demuxing|io error:|i/o error|\bread error\b|error in the pull function|connection reset|connection timed out|unexpected eof|http error 5\d\d',line,re.I):transfer_error=True
     m=re.search(r'\[download\]\s+(\d+(?:\.\d+)?)%',line)
     if m:j['progress']=min(99,float(m.group(1)))
   try:code=proc.wait(timeout=10)
   except subprocess.TimeoutExpired:raise RetryableSmartLink('Timeout saat menyelesaikan download')
   check_cancel(i)
   if transfer_error:raise RetryableSmartLink('Gangguan transfer/demux sumber terdeteksi')
   if code:
    if re.search(r'timeout|timed out|temporar|connection|http error (429|5\d\d)|incomplete|fragment|network',last_error,re.I):
     raise RetryableSmartLink('Download sementara gagal')
    raise ValueError('Smart Link gagal (exit '+str(code)+'). Periksa log '+i+'.log atau gunakan Full Download.')
  finally:
   if proc.poll() is None:stop_process(proc)
   try:proc.wait(timeout=10)
   except subprocess.TimeoutExpired:proc.kill();proc.wait()
   processes.pop(i,None)
 files=[x for x in folder.iterdir() if x.suffix in ('.mp4','.webm','.mkv')]
 if len(files)!=1:raise RetryableSmartLink('Segmen tidak ditemukan atau tidak lengkap')
 return str(files[0])

def adaptive_run(i,args,duration,encoder=None):
 j=jobs[i]; start=time.monotonic(); check_cancel(i)
 # A bounded adaptive/preparation runtime, scaled for slow CPUs and long clips.
 deadline=start+max(300,duration*30+120)
 with (DATA/'exports'/f'{i}.log').open('a',encoding='utf-8') as log:
  proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',start_new_session=os.name!='nt',cwd=ROOT);processes[i]=proc
  lines=queue.Queue()
  def reader():
   try:
    for line in proc.stdout:lines.put(line)
   finally:lines.put(None)
  threading.Thread(target=reader,daemon=True).start()
  failure_detail=''; structured=None; tail=[]
  try:
   while True:
    j['elapsed']=int(time.monotonic()-start)
    check_cancel(i)
    if time.monotonic()>=deadline:raise RenderFailure('PROCESS_TIMEOUT','Batas waktu rendering terlampaui')
    try:line=lines.get(timeout=.3)
    except queue.Empty:continue
    if line is None:break
    log.write(line);log.flush()
    if encoder is not None and line.startswith('KLIP_ENCODER_FAILURE:'):
     structured=parse_failure_line(line,encoder)
     continue
    j['detail']=line.strip()[-500:]
    tail=(tail+[line.strip()[-1000:]])[-12:]
    if 'RENDER_ERROR:' in line:failure_detail=line.strip()[-500:]
    m=re.match(r'([0-9.]+)s \|',line)
    if m:j['progress']=min(99,100*float(m.group(1))/duration)
   while proc.poll() is None:
    check_cancel(i)
    if time.monotonic()>=deadline:raise RenderFailure('PROCESS_TIMEOUT','Batas waktu finalisasi terlampaui')
    time.sleep(.1)
   code=proc.returncode
   check_cancel(i)
   if code:
    if structured is not None:raise structured
    detail=(failure_detail or f'Proses render gagal (exit {code})')+'. Periksa log '+i+'.log'
    raise RenderFailure(nonencoder_code('\n'.join(tail)),detail)
  finally:
   try:
    if proc.poll() is None:stop_process(proc)
    try:proc.wait(timeout=10)
    except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=10)
   finally:
    processes.pop(i,None)

def adaptive_with_fallback(i,q,c,input_path,folder,source_info,started):
 j=jobs[i]
 blacklist=set(j['encoder_blacklist'])
 ai=ROOT/'.venv-ai'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
 def event(entry):
  if entry['status']=='running':
   j.update(status='adaptive',encoder_actual=entry['encoder'],progress=0,detail=f"Encoder {entry['encoder']} | Percobaan {entry['attempt']}")
  validation_log(i,'ENCODER ATTEMPT | '+json.dumps(entry,ensure_ascii=True))
 def attempt(encoder,index):
  check_cancel(i)
  attempt_dir=Path(folder.name)/f'encoder-attempt-{index}'
  attempt_dir.mkdir()
  result=attempt_dir/'adaptive-result.mp4'
  try:
   logo=resolve_logo(q.logo)
   logo_args=['--logo-json',json.dumps(asdict(logo))] if logo else []
   if q.texts:
    vf=prepare_filters(text_layers(q),DATA/'fonts',attempt_dir)
    logo_args+=['--text-filter',vf,'--text-cwd',str(attempt_dir)]
   adaptive_run(i,[str(ai),'-u',str(ROOT/'ai_engine/adaptive_crop.py'),input_path,'--seconds',str(c.end-c.start),'--encoder',encoder,'--performance-mode',q.performance_mode,'--style',q.style,'--tracking-mode',q.tracking_mode,'--camera-mode','face_crop' if q.layout=='face_crop' else 'adaptive','--face-target',q.face_target,'--output',str(result),*logo_args],c.end-c.start,encoder=encoder)
   check_cancel(i)
   j.update(detail='Memvalidasi hasil video dan audio',progress=99)
   try:
    require_audio=q.layout=='adaptive' or source_info['audio']
    validate_streams(i,result,c.end-c.start,require_audio=require_audio,decode=True)
    report=quality_report(result,source_info,q,c,started)
    if (report['width'],report['height'])!=(1080,1920) or report['codec']!='h264' or (require_audio and not report['audio']) or report['warnings']:
     raise ValueError('Metadata output tidak memenuhi standar')
   except RenderCancelled:raise
   except Exception as exc:raise RenderFailure('OUTPUT_VALIDATION_FAILED',str(exc)) from exc
   check_cancel(i)
   return result,report
  except Exception:
   # Failed attempts never publish an MP4; remove only this attempt's folder.
   shutil.rmtree(attempt_dir)
   raise
 try:
  actual,(result,report)=run_with_fallback(j['encoder_requested'],j['encoder_available'],blacklist,j['encoder_attempts'],j['current'],attempt,lambda:check_cancel(i),event)
 finally:
  j['encoder_blacklist']=[e for e in SUPPORTED_AI_ENCODERS if e in blacklist]
 report.update(encoder_requested=j['encoder_requested'],encoder_actual=actual,performance_mode=q.performance_mode,tracking_mode=q.tracking_mode,layout=q.layout,face_target=q.face_target if q.layout=='face_crop' else None,fallback_used=actual!=j['encoder_initial'],encoder_attempts=[dict(e) for e in j['encoder_attempts'] if e['clip']==j['current']])
 return result,report

def worker(i,q,p):
 j=jobs[i]
 with queue_lock:
  with (DATA/'exports'/f'{i}.log').open('a',encoding='utf-8') as log:
   log.write(f"ENCODER SELECTION | requested={j['encoder_requested']} | actual={j['encoder_actual']}\n")
  for n,c in enumerate(q.clips):
   if j['cancel']:break
   j.update(status='processing',current=n+1,progress=0)
   started=time.monotonic(); name=f'{i}_{n+1:03}.mp4'; dest=DATA/'exports'/name; tmp=dest.with_suffix('.part.mp4')
   folder=None; input_path=p; offset=c.start
   if p.startswith('https://'):
    try:
     j['status']='fetching';folder=tempfile.TemporaryDirectory(dir=DATA);input_path=partial(i,p,c,Path(folder.name),q.quality,require_audio=q.layout in ('adaptive','face_crop'));offset=0;j.update(status='processing',progress=0,detail='Rendering FFmpeg')
    except Exception as e:
     if folder:folder.cleanup()
     j['errors'].append(str(e));break
   try: source_info=media_info(input_path)
   except Exception as e:
    if folder:folder.cleanup()
    j['errors'].append('Pemeriksaan sumber gagal: '+str(e));break
   if q.layout in ('adaptive','face_crop'):
    try:
     if j['cancel']:raise ValueError('Dibatalkan pengguna')
     if folder is None:folder=tempfile.TemporaryDirectory(dir=DATA)
     if not p.startswith('https://'):
      segment=Path(folder.name)/'local-segment.mp4'
      j.update(status='preparing',detail='Menyiapkan segmen original',progress=0)
      adaptive_run(i,['ffmpeg','-nostdin','-y','-ss',str(offset),'-i',input_path,'-t',str(c.end-c.start),'-map','0:v:0','-map','0:a:0?','-c:v','libx264','-preset','medium','-crf','17','-c:a','aac','-b:a','192k',str(segment)],c.end-c.start)
      input_path=str(segment)
     j.update(status='adaptive',detail='Smart Face Crop' if q.layout=='face_crop' else 'Analisis wajah dan rendering kamera adaptif',progress=0)
     result,report=adaptive_with_fallback(i,q,c,input_path,folder,source_info,started)
     if j['cancel']:raise ValueError('Dibatalkan pengguna')
     # DIAGNOSTIC_PERSIST_V0584
     try:
      diag_src=result.with_suffix('.json')
      diag_dir=DATA/'diagnostics'
      diag_dir.mkdir(parents=True,exist_ok=True)
      if diag_src.is_file():
       shutil.copy2(diag_src,diag_dir/(Path(name).stem+'.json'))
     except OSError as diag_error:
      print('Diagnostic save warning:',diag_error,flush=True)
     check_cancel(i)
     result.replace(dest)
     try:save_report(name,report)
     except Exception:dest.unlink(missing_ok=True);raise
     j['reports'][name]=report;j['files'].append(name)
    except Exception as e:j['errors'].append(str(e))
    finally:
     if folder:
      try:folder.cleanup()
      except OSError as exc:j['errors'].append('STORAGE_FAILED: Gagal membersihkan temporary files: '+str(exc))
    if j['errors'] or j['cancel']:break
    continue
   args=['ffmpeg','-nostdin','-y','-ss',str(offset),'-i',input_path,'-t',str(c.end-c.start)]
   if q.ratio!='original' and q.layout!='gaming_split':
    w,h={'9:16':(1080,1920),'1:1':(1080,1080),'16:9':(1920,1080)}[q.ratio]
    vf=f'scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2' if q.layout=='fit' else f'scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}'
    args+=['-vf',vf+',setsar=1']
   args+=['-map','0:v:0','-map','0:a:0?','-c:v','libx264','-preset','medium','-crf','17','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-movflags','+faststart','-progress','pipe:1','-nostats',str(tmp)]
   try:
    if q.layout=='gaming_split':
     args=compose_gaming(args,validate_gaming(q.gaming),resolve_logo(q.logo))
    elif q.logo is not None:
     w,h={'9:16':(1080,1920),'1:1':(1080,1080),'16:9':(1920,1080)}.get(q.ratio,(source_info['width'],source_info['height']))
     args=compose(args,resolve_logo(q.logo),width=w,height=h)
    if q.texts:
     if folder is None:folder=tempfile.TemporaryDirectory(dir=DATA)
     args=append_text(args,prepare_filters(text_layers(q),DATA/'fonts',folder.name))
    with (DATA/'exports'/f'{i}.log').open('a') as log:
     proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=log,text=True,start_new_session=os.name!='nt',cwd=folder.name if q.texts else None);processes[i]=proc
     for line in proc.stdout:
      if line.startswith('out_time_us='):
       try:j['progress']=min(99,100*int(line.split('=')[1])/1e6/(c.end-c.start))
       except ValueError:pass
      if j['cancel']:stop_process(proc)
     code=proc.wait();processes.pop(i,None)
    if code or j['cancel']:raise ValueError('Render gagal atau dibatalkan')
    if q.layout=='gaming_split':validate_streams(i,tmp,c.end-c.start,require_audio=source_info['audio'],decode=True)
    elif p.startswith('https://'):validate_streams(i,tmp,c.end-c.start,require_audio=source_info['audio'])
    elif abs(probe(tmp)-(c.end-c.start))>1:raise ValueError('Durasi output tidak sesuai timecode')
    check_cancel(i)
    report=quality_report(tmp,source_info,q,c,started);report.update(encoder_requested=j['encoder_requested'],encoder_actual='libx264',fallback_used=False)
    if q.layout=='gaming_split':
     if report['codec']!='h264' or report['warnings']:raise ValueError('Gaming Split QC metadata failed')
     report.update(layout='gaming_split',gaming=q.gaming)
     tmp.replace(dest)
     try:save_report(name,report)
     except Exception:dest.unlink(missing_ok=True);raise
    else:tmp.replace(dest);save_report(name,report)
    j['reports'][name]=report;j['files'].append(name)
   except Exception as e:tmp.unlink(missing_ok=True);j['errors'].append(str(e))
   finally:
    processes.pop(i,None)
    if folder:folder.cleanup()
  j.update(status='cancelled' if j['cancel'] else 'failed' if j['errors'] else 'completed',progress=100 if not j['cancel'] and not j['errors'] else j['progress'])
# AUTO_ENCODER_V062
SUPPORTED_AI_ENCODERS = ('h264_nvenc', 'h264_qsv', 'libx264')
def resolve_encoder(requested, available):
 if requested == 'auto':
  selected = next((e for e in SUPPORTED_AI_ENCODERS if e in available), None)
  if selected is None:raise HTTPException(400,'Tidak ada encoder AI kompatibel')
  return selected
 if requested not in SUPPORTED_AI_ENCODERS or requested not in available:
  raise HTTPException(400,'Encoder AI tidak kompatibel: '+requested)
 return requested

@app.post('/api/render')
def render(q:Render):
 try:resolve_logo(q.logo);text_layers(q)
 except ValueError as e:raise HTTPException(400,str(e))
 p,_,d=source(q.source_id)
 if not all(shutil.which(x) for x in ('ffmpeg','ffprobe')):raise HTTPException(400,'FFmpeg atau FFprobe tidak ditemukan')
 if p.startswith('https://') and not shutil.which('deno'):raise HTTPException(400,'Deno tidak ditemukan. Restart aplikasi setelah instalasi.')
 if q.quality not in (720,1080,1440,2160) or not q.clips or q.ratio not in ('original','9:16','1:1','16:9') or any(not 0<=c.start<c.end<=d for c in q.clips):raise HTTPException(400,'Konfigurasi tidak valid')
 if q.layout not in ('fit','crop','adaptive','gaming_split','face_crop') or q.style not in ('natural','cinematic','dramatic') or q.encoder not in ('auto','h264_nvenc','h264_qsv','libx264') or q.performance_mode not in ('fast','balanced','quality'):raise HTTPException(400,'Mode tidak valid')
 if q.layout=='gaming_split':
  if q.ratio!='9:16':raise HTTPException(400,'Gaming Split membutuhkan rasio 9:16')
  if q.encoder not in ('auto','libx264'):raise HTTPException(400,'Gaming Split tahap ini menggunakan CPU H.264')
  try:validate_gaming(q.gaming)
  except ValueError as e:raise HTTPException(400,str(e))
 elif q.gaming is not None:raise HTTPException(400,'Gaming config hanya untuk Gaming Split')
 if q.face_target not in ('largest','center','left','right') or (q.layout!='face_crop' and q.face_target!='largest'):raise HTTPException(400,'Target wajah tidak valid')
 if q.tracking_mode not in ('legacy','smart') or (q.layout not in ('adaptive','face_crop') and q.tracking_mode!='legacy'):raise HTTPException(400,'Mode tracking tidak valid')
 if q.layout=='face_crop':
  q.tracking_mode='smart'
  if not (ROOT/'ai_engine/face_crop.py').is_file():raise HTTPException(400,'Modul Face Crop belum tersedia')
 if q.layout in ('adaptive','face_crop'):
  if q.tracking_mode=='smart' and not (ROOT/'ai_engine/smart_tracking.py').is_file():raise HTTPException(400,'Modul Smart Tracking belum tersedia')
  if q.ratio!='9:16':raise HTTPException(400,'AI Adaptive / Face Crop membutuhkan rasio 9:16')
  if not all(x.is_file() for x in [ROOT/'.venv-ai'/('Scripts/python.exe' if os.name=='nt' else 'bin/python'),ROOT/'ai_engine/adaptive_crop.py',ROOT/'ai_engine/models/face_landmarker.task']):raise HTTPException(400,'AI environment, modul atau model belum tersedia')
 requested_encoder=q.encoder
 available=['libx264']
 if q.layout in ('adaptive','face_crop'):
  from hardware_detection import get_hardware_capabilities
  available=get_hardware_capabilities()['available_encoders']
  q.encoder=resolve_encoder(requested_encoder,available)
 else:q.encoder='libx264'
 i=uuid.uuid4().hex[:12];jobs[i]=dict(encoder_requested=requested_encoder,encoder_actual=q.encoder,encoder_initial=q.encoder,encoder_available=[e for e in SUPPORTED_AI_ENCODERS if e in available],encoder_blacklist=[],encoder_attempts=[],status='pending',current=0,total=len(q.clips),progress=0,files=[],reports={},errors=[],cancel=False);threading.Thread(target=worker,args=(i,q,p),daemon=True).start();return {'id':i}
@app.get('/api/jobs/{i}')
def status(i:str):
 if i not in jobs:
  raise HTTPException(404,'Job tidak ditemukan')
 return jobs[i]
@app.post('/api/jobs/{i}/cancel')
def cancel(i:str):
 if i not in jobs:
  raise HTTPException(404,'Job tidak ditemukan')
 jobs[i]['cancel']=True
 if i in processes:stop_process(processes[i])
 return {'ok':True}
@app.get('/api/output-library')
def output_library():
 with db() as c:
  c.execute('create table if not exists export_reports(name text primary key, report text not null)')
  reports=dict(c.execute('select name,report from export_reports'))
 out=[]
 for p in (DATA/'exports').glob('*.mp4'):
  if not re.fullmatch(r'[a-f0-9]{12}_\d{3,}\.mp4',p.name) or not p.is_file() or p.is_symlink():continue
  try:
   st=p.stat();m=json.loads(reports[p.name]) if p.name in reports else None
   out.append(dict(name=p.name,size=st.st_size,modified=st.st_mtime,report=m))
  except (OSError,ValueError):continue
 return sorted(out,key=lambda x:x['modified'],reverse=True)
@app.get('/api/export/{name}')
def export(name:str):
 if not re.fullmatch(r'[a-f0-9]{12}_\d{3,}\.mp4',name):raise HTTPException(400)
 return FileResponse(DATA/'exports'/name,filename=name)
@app.get('/api/preview/{name}')
def preview(name:str):
 if not re.fullmatch(r'[a-f0-9]{12}_\d{3,}\.mp4',name):raise HTTPException(400)
 p=DATA/'exports'/name
 if not p.is_file():raise HTTPException(404)
 return FileResponse(p,media_type='video/mp4')
@app.post('/api/open-exports')
def open_exports():
 if os.name!='nt':raise HTTPException(400,'Fitur ini khusus Windows')
 os.startfile(str(DATA/'exports'));return {'ok':True}
class Download(BaseModel):url:str
def youtube_url(url):
 from urllib.parse import urlparse,parse_qs
 u=urlparse(url)
 if u.scheme!='https' or u.username or u.password or u.hostname not in ('www.youtube.com','youtube.com','youtu.be','m.youtube.com'):raise HTTPException(400,'Gunakan link YouTube HTTPS')
 v=u.path.strip('/') if u.hostname=='youtu.be' else (parse_qs(u.query).get('v',[''])[0] if u.path=='/watch' else u.path.split('/')[-1] if u.path.startswith(('/shorts/','/live/')) else '')
 if not re.fullmatch(r'[A-Za-z0-9_-]{11}',v):raise HTTPException(400,'ID video tidak valid')
 return 'https://www.youtube.com/watch?v='+v
@app.post('/api/link')
def link(q:Download):
 url=youtube_url(q.url)
 try:
  r=subprocess.run([sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist','--skip-download','--dump-single-json','--',url],capture_output=True,text=True,timeout=90,check=True)
  m=json.loads(r.stdout);d=float(m['duration'])
  if not math.isfinite(d) or d<=0 or m.get('is_live'):raise ValueError('Durasi tidak tersedia atau live')
  with db() as c:
   old=c.execute('select id from sources where path=?',(url,)).fetchone();i=old[0] if old else uuid.uuid4().hex
   c.execute('insert or replace into sources values(?,?,?,?)',(i,url,m.get('title') or url,d))
  return dict(id=i,title=m.get('title') or url,duration=d,url=url)
 except Exception as e:raise HTTPException(400,'Metadata gagal: '+str(getattr(e,'stderr',None) or e)[-1200:])
@app.post('/api/download')
def download(q:Download):
 q.url=youtube_url(q.url)
 p=DATA/'sources'/uuid.uuid4().hex;p.mkdir()
 try:
  r=subprocess.run([sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist','--restrict-filenames','-f','bv*[height<=1080]+ba/b[height<=1080]','--merge-output-format','mp4','-o',str(p/'video.%(ext)s'),'--',q.url],capture_output=True,text=True,timeout=3600)
  if r.returncode:raise ValueError(r.stderr[-1500:])
  f=next(x for x in p.iterdir() if x.suffix in ('.mp4','.webm','.mkv'));return register(f,q.url)
 except Exception as e:raise HTTPException(400,str(e))

# APP-004A: transient analysis context, source-bound and separate from rendering.
analysis_sessions={}; analysis_lock=threading.Lock(); model_lock=threading.Lock()
class AnalysisSource(BaseModel):
 source_id:str=Field(max_length=64)
 language:str='id'
class AnalysisPrepare(BaseModel):
 source_id:str=Field(max_length=64)
 transcript:str=Field(max_length=ca.MAX_SUB)
 preset:str='viral'
 goal:str=Field(default='',max_length=2000)
 minimum:int=20
 maximum:int=60
 count:int=5
class AnalysisReview(BaseModel):
 source_id:str=Field(max_length=64)
 token:str=Field(max_length=64)
 result:str=Field(default='',max_length=ca.MAX_RESULT)
 model:str=Field(default='',max_length=64)
def analysis_get(q):
 with analysis_lock:
  entry=analysis_sessions.get(q.token)
  if not entry or entry['source_id']!=q.source_id or time.monotonic()-entry['created']>3600:raise HTTPException(400,'Sesi analisis tidak valid atau kedaluwarsa')
  return entry['prepared']
@app.post('/api/analysis/captions')
def analysis_captions(q:AnalysisSource):
 path,_,duration=source(q.source_id)
 if not path.startswith('https://') or q.language not in ('id','en'):raise HTTPException(400,'Pilih Smart Link YouTube dan bahasa subtitle')
 url=youtube_url(path)
 try:
  with tempfile.TemporaryDirectory() as directory:
   result=subprocess.run([sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist','--skip-download','--write-subs','--write-auto-subs','--sub-langs',q.language,'--sub-format','vtt','-o',str(Path(directory)/'caption.%(ext)s'),'--',url],capture_output=True,timeout=120)
   files=sorted(Path(directory).glob('*.vtt'))
   if result.returncode or len(files)!=1:raise ValueError('Subtitle bahasa terpilih tidak tersedia; impor SRT/VTT secara manual')
   if files[0].stat().st_size>ca.MAX_SUB:raise ValueError('Subtitle terlalu besar')
   raw=files[0].read_text(encoding='utf-8-sig')
   ca.parse_subtitles(raw,int(duration*1000))
   return dict(transcript=raw,language=q.language,source_id=q.source_id)
 except subprocess.TimeoutExpired:raise HTTPException(400,'Pengambilan subtitle timeout')
 except (ValueError,OSError,UnicodeError) as e:raise HTTPException(400,str(e))
@app.post('/api/analysis/prepare')
def analysis_prepare(q:AnalysisPrepare):
 _,_,duration=source(q.source_id)
 try:prepared=ca.prepare(q.transcript,int(duration*1000),q.preset,q.goal,q.minimum,q.maximum,q.count)
 except ValueError as e:raise HTTPException(400,str(e))
 token=uuid.uuid4().hex
 with analysis_lock:
  while len(analysis_sessions)>=8:analysis_sessions.pop(next(iter(analysis_sessions)))
  analysis_sessions[token]=dict(source_id=q.source_id,prepared=prepared,created=time.monotonic())
 return dict(token=token,prompt=ca.SYSTEM+'\n\n'+prepared['request'],segment_count=prepared['segment_count'],available_count=prepared['available_count'],coverage=prepared['coverage'],truncated=prepared['truncated'],source_id=q.source_id)
@app.post('/api/analysis/review')
def analysis_review(q:AnalysisReview):
 prepared=analysis_get(q)
 try:
  result=ca.validate(q.result,prepared)
 except ValueError as e:raise HTTPException(400,str(e))
 return dict(source_id=q.source_id,result=result,mode='transcript_only',render_started=False)
@app.post('/api/analysis/local')
def analysis_local(q:AnalysisReview):
 prepared=analysis_get(q)
 if not model_lock.acquire(blocking=False):raise HTTPException(409,'Analisis lokal masih berjalan')
 try:
  result=ca.validate(ca.ollama(prepared,q.model),prepared)
  return dict(source_id=q.source_id,result=result,mode='transcript_only',render_started=False)
 except ValueError as e:raise HTTPException(400,str(e))
 finally:model_lock.release()

class ASRRequest(BaseModel):
 source_id:str=Field(max_length=64)
 start:float
 end:float
 language:str='auto'
@app.get('/api/analysis/asr-status')
def analysis_asr_status():
 return dict(installed=asr.installed(ROOT),mode='cpu_int8',optional=True,max_range=asr.MAX_RANGE,max_remote_duration=asr.MAX_REMOTE)
@app.post('/api/analysis/transcribe')
def analysis_transcribe(q:ASRRequest):
 path,_,duration=source(q.source_id)
 remote=path.startswith('https://')
 if remote:path=youtube_url(path)
 if not model_lock.acquire(blocking=False):raise HTTPException(409,'Analisis atau transkripsi masih berjalan')
 try:
  r=asr.transcribe(ROOT,path,duration,q.start,q.end,q.language,remote)
  ca.parse_subtitles(r['transcript'],int(duration*1000))
  return dict(**r,source_id=q.source_id,render_started=False)
 except (ValueError,OSError) as e:raise HTTPException(400,str(e))
 finally:model_lock.release()

# APP-004D: one local inference worker, bounded batches, in-memory source-bound results.
long_jobs={};long_lock=threading.Lock()
class LongAnalysisRequest(AnalysisPrepare):
 model:str=Field(max_length=64)
class LongJobRequest(BaseModel):
 source_id:str=Field(max_length=64)
 job_id:str=Field(max_length=64)
def long_worker(jid,plan,model):
 completed=[];errors=[]
 try:
  with long_lock:
   job=long_jobs[jid];job['status']='running'
  for i,chunk in enumerate(plan['chunks']):
   with long_lock:
    if job['cancel']:break
    job['current']=i+1
   try:
    raw=ca.ollama(chunk,model)
    ca.validate(raw,chunk)
    completed.append((i,raw))
   except Exception as exc:
    errors.append(dict(batch=i+1,reason=str(exc)[:300] if isinstance(exc,ValueError) else 'Mesin AI gagal'))
    # Abort on a first transport/model failure; a malformed batch may be skipped.
    if i==0 and not completed and isinstance(exc,ValueError) and ('Ollama lokal' in str(exc) or 'Model tidak' in str(exc)):break
   with long_lock:job.update(processed=i+1,validated=len(completed),errors=list(errors))
  with long_lock:
   cancelled=job['cancel']
  result=la.merge(plan,completed,cancelled,errors)
  with long_lock:
   job.update(status='cancelled' if cancelled else 'completed' if completed else 'failed',output=result,finished=time.monotonic())
 except Exception:
  with long_lock:long_jobs[jid].update(status='failed',error='Penggabungan hasil gagal',finished=time.monotonic())
 finally:model_lock.release()
@app.post('/api/analysis/long-start')
def analysis_long_start(q:LongAnalysisRequest):
 _,_,duration=source(q.source_id)
 if q.model not in ('qwen2.5:3b','qwen2.5:7b','qwen3:4b','gemma3:4b'):raise HTTPException(400,'Model tidak didukung')
 try:plan=la.prepare_chunks(q.transcript,int(duration*1000),q.preset,q.goal,q.minimum,q.maximum,q.count)
 except ValueError as e:raise HTTPException(400,str(e))
 if not model_lock.acquire(blocking=False):raise HTTPException(409,'Analisis/transkripsi masih berjalan')
 jid=uuid.uuid4().hex
 try:
  with long_lock:
   while len(long_jobs)>=4:long_jobs.pop(next(iter(long_jobs)))
   long_jobs[jid]=dict(source_id=q.source_id,status='queued',current=0,processed=0,validated=0,total=len(plan['chunks']),cancel=False,errors=[],output=None,started=time.monotonic())
  threading.Thread(target=long_worker,args=(jid,plan,q.model),daemon=True).start()
  return dict(job_id=jid,total=len(plan['chunks']),cue_count=len(plan['segments']),source_id=q.source_id)
 except Exception:
  with long_lock:long_jobs.pop(jid,None)
  model_lock.release()
  raise
@app.post('/api/analysis/long-status')
def analysis_long_status(q:LongJobRequest):
 with long_lock:
  job=long_jobs.get(q.job_id)
  if not job or job['source_id']!=q.source_id:raise HTTPException(404,'Sesi analisis tidak ditemukan')
  return dict(**job,elapsed=round(time.monotonic()-job['started'],1))
@app.post('/api/analysis/long-cancel')
def analysis_long_cancel(q:LongJobRequest):
 with long_lock:
  job=long_jobs.get(q.job_id)
  if not job or job['source_id']!=q.source_id:raise HTTPException(404,'Sesi analisis tidak ditemukan')
  if job['status'] in ('queued','running'):job['cancel']=True
  return dict(cancel_requested=job['cancel'],status=job['status'])

@app.get('/api/hardware')
def hardware_capabilities():
 from hardware_detection import get_hardware_capabilities
 return get_hardware_capabilities()

app.mount('/',StaticFiles(directory=ROOT/'static',html=True),name='ui')
