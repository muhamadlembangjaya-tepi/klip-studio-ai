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
import long_asr as lasr
import smart_analysis as smart
import smart_youtube as smartyt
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
def quality_report(output,source_info,q,c,started,draft=False):
 m=media_info(output); expected={'9:16':(1080,1920),'1:1':(1080,1080),'16:9':(1920,1080)}.get(q.ratio)
 if draft and expected and q.layout!="gaming_split":expected=tuple(v//2 for v in expected)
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
class CropFocus(BaseModel):
 mode:str=Field(pattern='^(follow|fixed)$')
 x:float=Field(ge=0,le=1)
 y:float=Field(ge=0,le=1)
 at:float=Field(default=0,ge=0,le=86400)

def _make_guide(i,segment,c,result):
 folder=_output_dir(i)
 frames=json.loads(result.with_suffix('.json').read_text(encoding='utf8'))
 if not frames:return
 guide=[[r['time_ms'],r['view'],r['target'],r['faces']] for r in frames]
 (folder/'guide.json').write_text(json.dumps(guide,separators=(',',':')),encoding='utf8')
 args=['ffmpeg','-nostdin','-loglevel','error','-y','-i',str(segment),'-t',str(c.end-c.start),'-map','0:v:0','-an','-vf','scale=854:480:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1','-c:v','libx264','-preset','ultrafast','-crf','24','-pix_fmt','yuv420p','-movflags','+faststart',str(folder/'guide.mp4')]
 adaptive_run(i,args,c.end-c.start)
 jobs[i]['guide_ready']=True

@app.get('/api/crop-guide/{i}/{kind}')
def crop_guide(i:str,kind:str):
 with _preview_guard:
  if i not in _preview_dirs or jobs[i]['status']!='completed' or not jobs[i].get('guide_ready') or kind not in ('frames','video'):
   raise HTTPException(404,'Panduan tidak tersedia')
  video=kind=='video'
  return FileResponse(_output_dir(i)/('guide.mp4' if video else 'guide.json'),media_type='video/mp4' if video else 'application/json',headers={'Cache-Control':'no-store'})

class Clip(BaseModel):start:float;end:float;focus:CropFocus|None=None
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
from pathlib import Path
import re, shutil, subprocess, textwrap
import clip_analysis as ca
from pydantic import BaseModel, Field
from typing import Literal

class CaptionL(BaseModel):
 raw:str=Field(min_length=1,max_length=2000000)
 style:Literal['lime','gold','rose','aqua','plain','custom']='lime'
 text_color:str=Field(default='#ffffff',pattern=r'^#[a-fA-F0-9]{6}$')
 highlight_color:str=Field(default='#ffda41',pattern=r'^#[a-fA-F0-9]{6}$')
 x:int=Field(default=50,ge=10,le=90)
 words:int=Field(default=4,ge=1,le=5)
 case:Literal['original','upper','lower','title','sentence']='original'
 font:Literal['bold','italic','regular','auto']='bold'
 font_id:str=Field(default='',pattern=r'^(?:[a-f0-9]{64}\.(?:ttf|otf))?$')
 effect:Literal['outline','thick','shadow','box','clean']='outline'
 spacing:int=Field(default=0,ge=-2,le=6)
 y:int=Field(default=65,ge=15,le=88)
 size:int=Field(default=5,ge=3,le=7)

def verify_l(q,duration,preview):
 if not q.captions:return
 caption_face_r(q.captions,DATA/'fonts')
 rows=ca.parse_subtitles(q.captions.raw,round(duration*1000))
 if not preview:
  for i,c in enumerate(q.clips,1):
   if not any(r['start_ms']<round(c.end*1000) and r['end_ms']>round(c.start*1000) for r in rows):
    raise ValueError(f'Klip {i} belum memiliki subtitle. Lengkapi transkrip atau matikan subtitle.')
 filters=subprocess.run(['ffmpeg','-hide_banner','-filters'],capture_output=True,timeout=10)
 if not re.search(rb'\bass\s+V->V',filters.stdout):
  raise ValueError('FFmpeg ini belum mendukung subtitle ASS. Gunakan FFmpeg dengan libass atau matikan subtitle.')

def stamp(t):
 return f'{t//360000}:{t//6000%60:02}:{t//100%60:02}.{t%100:02}'

def write_l(q,c,folder,fonts,source):
 cap=q.captions
 if not cap:return ''
 w,h={'9:16':(1080,1920),'1:1':(1080,1080),'16:9':(1920,1080)}.get(q.ratio,(source['width'],source['height']))
 size=round(min(h*cap.size/100,w*.089))
 y=round(h*cap.y/100)
 asset,family,is_bold,is_italic=caption_face_r(cap,fonts)
 bold=is_bold if cap.font=='auto' and asset else cap.font!='regular'
 italic=is_italic if cap.font=='auto' and asset else cap.font=='italic' or is_italic
 if asset and is_bold:bold=True
 outline=max(1,round(size*({'outline':.055,'thick':.085,'box':.12}.get(cap.effect,0)))) if cap.effect in ('outline','thick','box') else 0
 shadow=max(1,round(size*.07)) if cap.effect=='shadow' else 1 if cap.effect in ('outline','thick') else 0
 border=3 if cap.effect=='box' else 1
 outline_color='&H30090909' if border==3 else '&H00090909'
 spacing=round(cap.spacing*size/80,2)
 def bgr(c):return (c[5:7]+c[3:5]+c[1:3]).upper()
 primary=bgr(cap.text_color)
 color={'lime':'39FFE0','gold':'41DAFF','rose':'8659FF','aqua':'D5EA55','plain':primary,'custom':bgr(cap.highlight_color)}[cap.style]
 header=f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Clip,{family},{size},&H00{primary},&H00{primary},{outline_color},&H40000000,{-1 if bold else 0},{-1 if italic else 0},0,0,100,100,{spacing},0,{border},{outline},{shadow},5,20,20,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
 lines=[]
 rows=ca.parse_subtitles(cap.raw,10**12)
 start,end=round(c.start*1000),round(c.end*1000)
 # Keep word placement on the source clock across short previews and full exports.
 for i,r in enumerate(rows):
  a,b=r['start_ms'],r['end_ms']
  if b<=start or a>=end:continue
  limit=min(end,rows[i+1]['start_ms'] if i+1<len(rows) else b)
  if limit<=a:continue
  clean=re.sub(r'[\x00-\x1f]',' ',r['text']).translate(str.maketrans({'{':'(', '}':')',chr(92):'／'}))
  if cap.case=='upper':clean=clean.upper()
  elif cap.case=='lower':clean=clean.lower()
  elif cap.case=='title':clean=re.sub(r'(^|\s)(\S)',lambda m:m[1]+m[2].upper(),clean.lower())
  elif cap.case=='sentence':clean=clean[:1].upper()+clean[1:].lower()
  words=clean.split()
  if not words:continue
  n=len(words)
  for j in range(0,n,cap.words):
   part=words[j:j+cap.words]
   for k in range(1 if cap.style=='plain' else len(part)):
    lo=max(start,a+(b-a)*(j+k)/n)
    hi=min(limit,a+(b-a)*(j+(len(part) if cap.style=='plain' else k+1))/n)
    l,t=round((lo-start)/10),round((hi-start)/10)
    if t<=l:continue
    shown=[]
    for m,word in enumerate(part):
     if k==m and cap.style!='plain':word=r'{\1c&H'+color+r'&}'+word+r'{\1c&H'+primary+r'&}'
     shown.append(word)
    text=r'{\pos('+str(round(w*cap.x/100))+','+str(y)+')}'+' '.join(shown)
    lines.append(f'Dialogue: 0,{stamp(l)},{stamp(t)},Clip,,0,0,0,,{text}')
    if len(lines)>30000:raise ValueError('Terlalu banyak kata dalam satu klip.')
 if not lines:return ''
 folder=Path(folder)
 (folder/'captions.ass').write_text(header+'\n'.join(lines)+'\n',encoding='utf8')
 font_dir=folder/'captionfonts'
 if asset:
  font_dir.mkdir(exist_ok=True)
  shutil.copyfile(asset,font_dir/asset.name)
  variants=[]
 else:variants=[('bold','1b5f2da6f4cadce4c05b9ecebe3a6fcd374eb95ae443605e799f4c3287978939.ttf'),('regular','bade59d822652f76e6941aa87b40a87c13d1cc70db98ededb5011127efafd1d3.ttf')]
 for variant,asset in variants:
  font=Path(fonts)/asset
  if font.is_file():
   font_dir.mkdir(exist_ok=True)
   shutil.copyfile(font,font_dir/(variant+'.ttf'))
 if font_dir.is_dir():return 'ass=filename=captions.ass:fontsdir=captionfonts'
 return 'ass=filename=captions.ass'

def mix_l(q,c,folder,fonts,source):
 from text_composer import TextLayer,prepare_filters
 normal=prepare_filters([TextLayer(**x.model_dump()) for x in q.texts],fonts,folder) if q.texts else ''
 sub=write_l(q,c,folder,fonts,source)
 return ','.join(filter(None,[normal,sub])) or 'null'

class Render(BaseModel):captions:CaptionL|None=None;source_id:str;clips:list[Clip];ratio:str='original';layout:str='fit';quality:int=2160;style:str="cinematic";encoder:str="auto";performance_mode:str="quality";tracking_mode:str="legacy";face_target:str="largest";gaming:dict|None=None;logo:LogoSettings|None=None;texts:list[TextSettings]=Field(default_factory=list,max_length=10)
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
 with (_output_dir(i)/f'{i}.log').open('a',encoding='utf-8') as log:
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
 with (_output_dir(i)/f'{i}.log').open('a',encoding='utf-8') as log:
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
 with (_output_dir(i)/f'{i}.log').open('a',encoding='utf-8') as log:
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
   j.update(status='face_crop',encoder_actual=entry['encoder'],progress=0,detail=f"Encoder {entry['encoder']} | Percobaan {entry['attempt']}")
  validation_log(i,'ENCODER ATTEMPT | '+json.dumps(entry,ensure_ascii=True))
 def attempt(encoder,index):
  check_cancel(i)
  attempt_dir=Path(folder.name)/f'encoder-attempt-{index}'
  attempt_dir.mkdir()
  result=attempt_dir/'adaptive-result.mp4'
  try:
   logo=resolve_logo(q.logo)
   logo_args=['--logo-json',json.dumps(asdict(logo))] if logo else []
   if i in _preview_dirs:logo_args+=['--draft']
   if c.focus:logo_args+=['--focus-json',json.dumps(c.focus.model_dump())]
   if q.texts or q.captions:
    vf=mix_l(q,c,attempt_dir,DATA/'fonts',source_info)
    logo_args+=['--text-filter',vf,'--text-cwd',str(attempt_dir)]
   adaptive_run(i,[str(ai),'-u',str(ROOT/'ai_engine/adaptive_crop.py'),input_path,'--seconds',str(c.end-c.start),'--encoder',encoder,'--performance-mode',q.performance_mode,'--style',q.style,'--tracking-mode',q.tracking_mode,'--camera-mode','face_crop','--face-target',q.face_target,'--output',str(result),*logo_args],c.end-c.start,encoder=encoder)
   check_cancel(i)
   j.update(detail='Memvalidasi hasil video dan audio',progress=99)
   try:
    require_audio=source_info['audio']
    validate_streams(i,result,c.end-c.start,require_audio=require_audio,decode=True)
    report=quality_report(result,source_info,q,c,started,draft=i in _preview_dirs)
    if (report['width'],report['height'])!=((540,960) if i in _preview_dirs else (1080,1920)) or report['codec']!='h264' or (require_audio and not report['audio']) or report['warnings']:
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

# APP-004P: consolidated
def fit_blur_filter(w,h):
 # Blur a small copy first (less CPU), then fill the background at output resolution.
 bw,bh=max(2,w//8*2),max(2,h//8*2)
 return (f'split=2[fitbg][fitfg];[fitbg]scale={bw}:{bh}:force_original_aspect_ratio=increase:force_divisible_by=2,'
         f'crop={bw}:{bh},boxblur=luma_radius=10:luma_power=2:chroma_radius=5:chroma_power=2,scale={w}:{h}:flags=bilinear,setsar=1[blur];'
         f'[fitfg]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,setsar=1[front];'
         '[blur][front]overlay=(W-w)/2:(H-h)/2:shortest=1')

def worker(i,q,p):
 j=jobs[i]
 with queue_lock:
  with (_output_dir(i)/f'{i}.log').open('a',encoding='utf-8') as log:
   log.write(f"ENCODER SELECTION | requested={j['encoder_requested']} | actual={j['encoder_actual']}\n")
  for n,c in enumerate(q.clips):
   if j['cancel']:break
   j.update(status='processing',current=n+1,progress=0)
   started=time.monotonic(); name=f'{i}_{n+1:03}.mp4'; dest=_output_dir(i)/name; tmp=dest.with_suffix('.part.mp4')
   folder=None; input_path=p; offset=c.start
   if p.startswith('https://'):
    try:
     j['status']='fetching';folder=tempfile.TemporaryDirectory(dir=DATA);input_path=partial(i,p,c,Path(folder.name),min(q.quality,720) if i in _preview_dirs else q.quality,require_audio=q.layout=='face_crop');offset=0;j.update(status='processing',progress=0,detail='Rendering FFmpeg')
    except Exception as e:
     if folder:folder.cleanup()
     j['errors'].append(str(e));break
   try: source_info=media_info(input_path)
   except Exception as e:
    if folder:folder.cleanup()
    j['errors'].append('Pemeriksaan sumber gagal: '+str(e));break
   if q.layout=='face_crop':
    try:
     if j['cancel']:raise ValueError('Dibatalkan pengguna')
     if folder is None:folder=tempfile.TemporaryDirectory(dir=DATA)
     if not p.startswith('https://'):
      segment=Path(folder.name)/'local-segment.mp4'
      j.update(status='preparing',detail='Menyiapkan segmen original',progress=0)
      adaptive_run(i,['ffmpeg','-nostdin','-y','-ss',str(offset),'-i',input_path,'-t',str(c.end-c.start),'-map','0:v:0','-map','0:a:0?','-c:v','libx264','-preset','ultrafast' if i in _preview_dirs or i in _edit_dirs else 'medium','-crf','20' if i in _preview_dirs else '17','-c:a','aac','-b:a','192k',str(segment)],c.end-c.start)
      input_path=str(segment)
     j.update(status='face_crop',detail='Smart Face Tracking',progress=0)
     result,report=adaptive_with_fallback(i,q,c,input_path,folder,source_info,started)
     if j['cancel']:raise ValueError('Dibatalkan pengguna')
     if i in _preview_dirs:
      try:_make_guide(i,input_path,c,result)
      except Exception:
       check_cancel(i)
       j['guide_ready']=False
     # DIAGNOSTIC_PERSIST_V0584
     try:
      diag_src=result.with_suffix('.json')
      diag_dir=DATA/'diagnostics'
      diag_dir.mkdir(parents=True,exist_ok=True)
      if i not in _preview_dirs and i not in _edit_dirs and diag_src.is_file():
       shutil.copy2(diag_src,diag_dir/(Path(name).stem+'.json'))
     except OSError as diag_error:
      print('Diagnostic save warning:',diag_error,flush=True)
     check_cancel(i)
     result.replace(dest)
     try:
      if i not in _preview_dirs and i not in _edit_dirs:save_report(name,report)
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
    if i in _preview_dirs:w,h=w//2,h//2
    vf=fit_blur_filter(w,h) if q.layout=='fit' else f'scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}'
    args+=['-vf',vf+',setsar=1']
   args+=['-map','0:v:0','-map','0:a:0?','-c:v','libx264','-preset','ultrafast' if i in _preview_dirs else 'medium','-crf','23' if i in _preview_dirs else '17','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-movflags','+faststart','-progress','pipe:1','-nostats',str(tmp)]
   try:
    if q.layout=='gaming_split':
     args=compose_gaming(args,validate_gaming(q.gaming),resolve_logo(q.logo))
    elif q.logo is not None:
     w,h={'9:16':(1080,1920),'1:1':(1080,1080),'16:9':(1920,1080)}.get(q.ratio,(source_info['width'],source_info['height']))
     if i in _preview_dirs and q.ratio!='original':w,h=w//2,h//2
     args=compose(args,resolve_logo(q.logo),width=w,height=h)
    if q.texts or q.captions:
     if folder is None:folder=tempfile.TemporaryDirectory(dir=DATA)
     args=append_text(args,mix_l(q,c,folder.name,DATA/'fonts',source_info))
    with (_output_dir(i)/f'{i}.log').open('a') as log:
     proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=log,text=True,start_new_session=os.name!='nt',cwd=folder.name if q.texts or q.captions else None);processes[i]=proc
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
    report=quality_report(tmp,source_info,q,c,started,draft=i in _preview_dirs);report.update(encoder_requested=j['encoder_requested'],encoder_actual='libx264',fallback_used=False)
    if q.layout=='gaming_split':
     if report['codec']!='h264' or report['warnings']:raise ValueError('Gaming Split QC metadata failed')
     report.update(layout='gaming_split',gaming=q.gaming)
     tmp.replace(dest)
     try:
      if i not in _preview_dirs and i not in _edit_dirs:save_report(name,report)
     except Exception:dest.unlink(missing_ok=True);raise
    else:
     tmp.replace(dest)
     if i not in _preview_dirs and i not in _edit_dirs:save_report(name,report)
    j['reports'][name]=report;j['files'].append(name)
   except Exception as e:tmp.unlink(missing_ok=True);j['errors'].append(str(e))
   finally:
    processes.pop(i,None)
    if folder:folder.cleanup()
  j.update(status='cancelled' if j['cancel'] else 'failed' if j['errors'] else 'finalizing' if i in _edit_dirs else 'completed',progress=100 if not j['cancel'] and not j['errors'] else j['progress'])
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

# APP-004K
from starlette.background import BackgroundTask
_preview_dirs={}
_edit_dirs={}
_preview_guard=threading.Lock()
def _output_dir(i):
 folder=_preview_dirs.get(i)
 return Path(folder.name) if folder else _edit_dirs.get(i,DATA/'exports')

def _discard_preview(i):
 with _preview_guard:
  folder=_preview_dirs.pop(i,None)
  if folder is None:return
  jobs.pop(i,None)
 try:folder.cleanup()
 except OSError:pass

def _preview_worker(i,q,p):
 try:worker(i,q,p)
 except Exception as e:
  jobs[i]['errors'].append(str(e))
  jobs[i]['status']='failed'
 finally:
  timer=threading.Timer(600,_discard_preview,args=(i,))
  timer.daemon=True
  timer.start()

@app.post('/api/clip-preview')
def start_preview(q:Render):
 if len(q.clips)!=1 or not 0<q.clips[0].end-q.clips[0].start<=60.00001:
  raise HTTPException(400,'Pilih satu klip maksimal 60 detik.')
 with _preview_guard:
  if any(jobs[k]['status'] not in ('failed','completed','cancelled') for k in _preview_dirs):
   raise HTTPException(409,'Pratinjau masih diproses.')
  q.performance_mode='fast'
  return _start_render(q,True)

@app.get('/api/clip-preview/{i}')
def read_preview(i:str):
 with _preview_guard:
  if i not in _preview_dirs or jobs[i]['status']!='completed' or not jobs[i]['files']:
   raise HTTPException(404,'Pratinjau belum siap atau sudah berakhir.')
  path=_output_dir(i)/jobs[i]['files'][0]
  if not path.is_file():raise HTTPException(404,'Cuplikan tidak tersedia.')
  jobs[i]['status']='delivered'
  return FileResponse(path,media_type='video/mp4',headers={'Cache-Control':'no-store'},background=BackgroundTask(_discard_preview,i))

@app.post('/api/render')
def render(q:Render):
 return _start_render(q,False)

def _start_render(q,preview_mode,prepare_titles=None):
 try:resolve_logo(q.logo);text_layers(q)
 except ValueError as e:raise HTTPException(400,str(e))
 p,_,d=source(q.source_id)
 try:verify_l(q,d,preview_mode)
 except (ValueError,subprocess.TimeoutExpired) as e:raise HTTPException(400,str(e))
 if not all(shutil.which(x) for x in ('ffmpeg','ffprobe')):raise HTTPException(400,'FFmpeg atau FFprobe tidak ditemukan')
 if p.startswith('https://') and not shutil.which('deno'):raise HTTPException(400,'Deno tidak ditemukan. Restart aplikasi setelah instalasi.')
 if q.quality not in (720,1080,1440,2160) or not q.clips or q.ratio not in ('original','9:16','1:1','16:9') or any(not 0<=c.start<c.end<=d for c in q.clips):raise HTTPException(400,'Konfigurasi tidak valid')
 if q.layout not in ('fit','crop','gaming_split','face_crop') or q.style not in ('natural','cinematic','dramatic') or q.encoder not in ('auto','h264_nvenc','h264_qsv','libx264') or q.performance_mode not in ('fast','balanced','quality'):raise HTTPException(400,'Mode tidak valid')
 if q.layout=='gaming_split':
  if q.ratio!='9:16':raise HTTPException(400,'Gaming Split membutuhkan rasio 9:16')
  if q.encoder not in ('auto','libx264'):raise HTTPException(400,'Gaming Split tahap ini menggunakan CPU H.264')
  try:validate_gaming(q.gaming)
  except ValueError as e:raise HTTPException(400,str(e))
 elif q.gaming is not None:raise HTTPException(400,'Gaming config hanya untuk Gaming Split')
 if q.face_target not in ('largest','center','left','right') or (q.layout!='face_crop' and q.face_target!='largest'):raise HTTPException(400,'Target wajah tidak valid')
 if q.tracking_mode not in ('legacy','smart') or (q.layout!='face_crop' and q.tracking_mode!='legacy'):raise HTTPException(400,'Mode tracking tidak valid')
 if q.layout=='face_crop':
  q.tracking_mode='smart'
  if not (ROOT/'ai_engine/face_crop.py').is_file():raise HTTPException(400,'Modul Face Crop belum tersedia')
 if q.layout=='face_crop':
  if q.tracking_mode=='smart' and not (ROOT/'ai_engine/smart_tracking.py').is_file():raise HTTPException(400,'Modul Smart Tracking belum tersedia')
  if q.ratio!='9:16':raise HTTPException(400,'Smart Face Tracking membutuhkan rasio 9:16')
  if not all(x.is_file() for x in [ROOT/'.venv-ai'/('Scripts/python.exe' if os.name=='nt' else 'bin/python'),ROOT/'ai_engine/adaptive_crop.py',ROOT/'ai_engine/models/face_landmarker.task']):raise HTTPException(400,'AI environment, modul atau model belum tersedia')
 requested_encoder=q.encoder
 available=['libx264']
 if q.layout=='face_crop':
  from hardware_detection import get_hardware_capabilities
  available=get_hardware_capabilities()['available_encoders']
  q.encoder=resolve_encoder(requested_encoder,available)
 else:q.encoder='libx264'
 i=uuid.uuid4().hex[:12];jobs[i]=dict(encoder_requested=requested_encoder,encoder_actual=q.encoder,encoder_initial=q.encoder,encoder_available=[e for e in SUPPORTED_AI_ENCODERS if e in available],encoder_blacklist=[],encoder_attempts=[],status='pending',current=0,total=len(q.clips),progress=0,files=[],reports={},errors=[],cancel=False)
 try:
  if preview_mode:_preview_dirs[i]=tempfile.TemporaryDirectory(prefix='clip-preview-',dir=DATA)
  if prepare_titles is not None:
   project=DATA/'edit-projects'/i
   project.mkdir(parents=True,exist_ok=False)
   _edit_dirs[i]=project
   threading.Thread(target=edit_prepare_worker,args=(i,q,p,prepare_titles),daemon=True).start()
  else:threading.Thread(target=_preview_worker if preview_mode else worker,args=(i,q,p),daemon=True).start()
 except Exception:
  jobs.pop(i,None)
  folder=_preview_dirs.pop(i,None)
  if folder:folder.cleanup()
  project=_edit_dirs.pop(i,None)
  if project:shutil.rmtree(project,ignore_errors=True)
  raise
 return {'id':i}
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
  r=subprocess.run(smartyt.yt_args()+['--skip-download','--dump-single-json','--',url],capture_output=True,text=True,timeout=90,check=True)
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

# APP-004E: a source-bound cooperative ASR job, with shared inference mutex.
asr_jobs={};asr_lock=threading.Lock()
def asr_long_worker(jid,path,duration,ranges,language,remote):
 def cancelled():
  with asr_lock:return asr_jobs[jid]['cancel']
 def notify(**fields):
  with asr_lock:asr_jobs[jid].update(fields)
 try:
  notify(status='running')
  result=lasr.transcribe_long(ROOT,path,duration,ranges,language,remote,cancelled,notify)
  with asr_lock:
   entry=asr_jobs[jid]
   stopped=entry['cancel'] or result is None
   entry.update(status='cancelled' if stopped else 'completed',phase='done',
                output=None if stopped else result,finished=time.monotonic())
 except Exception as exc:
  with asr_lock:
   entry=asr_jobs[jid]
   entry.update(status='cancelled' if entry['cancel'] else 'failed',phase='done',
                error=str(exc)[:300] if isinstance(exc,ValueError) else 'Mesin transkripsi gagal',
                output=None,finished=time.monotonic())
 finally:model_lock.release()
@app.post('/api/analysis/asr-long-start')
def analysis_asr_long_start(q:ASRRequest):
 path,_,duration=source(q.source_id)
 remote=path.startswith('https://')
 if remote:path=youtube_url(path)
 try:ranges=lasr.plan_ranges(q.start,q.end,duration,q.language,remote)
 except ValueError as exc:raise HTTPException(400,str(exc))
 if not asr.installed(ROOT):raise HTTPException(400,'Mesin/model ASR belum tersedia')
 if not model_lock.acquire(blocking=False):raise HTTPException(409,'Analisis/transkripsi masih berjalan')
 jid=uuid.uuid4().hex
 try:
  with asr_lock:
   while len(asr_jobs)>=4:asr_jobs.pop(next(iter(asr_jobs)))
   asr_jobs[jid]=dict(source_id=q.source_id,status='queued',phase='queued',current=0,
      processed=0,total=len(ranges),segment_count=0,silent_chunks=0,processed_seconds=0,
      total_seconds=(ranges[-1][1]-ranges[0][0])/1000,cancel=False,output=None,started=time.monotonic())
  threading.Thread(target=asr_long_worker,args=(jid,path,duration,ranges,q.language,remote),daemon=True).start()
  return dict(source_id=q.source_id,job_id=jid,total=len(ranges))
 except Exception:
  with asr_lock:asr_jobs.pop(jid,None)
  model_lock.release()
  raise
@app.post('/api/analysis/asr-long-status')
def analysis_asr_long_status(q:LongJobRequest):
 with asr_lock:
  entry=asr_jobs.get(q.job_id)
  if not entry or entry['source_id']!=q.source_id:raise HTTPException(404,'Sesi transkripsi tidak ditemukan')
  return dict(**entry,elapsed=round(time.monotonic()-entry['started'],1))
@app.post('/api/analysis/asr-long-cancel')
def analysis_asr_long_cancel(q:LongJobRequest):
 with asr_lock:
  entry=asr_jobs.get(q.job_id)
  if not entry or entry['source_id']!=q.source_id:raise HTTPException(404,'Sesi transkripsi tidak ditemukan')
  if entry['status'] in ('queued','running'):entry['cancel']=True
  return dict(cancel_requested=entry['cancel'],status=entry['status'])

# APP-004F: one job acquires the transcript, prepares batches and recommends clips.
smart_jobs={};smart_lock=threading.Lock()
class SmartAnalysisRequest(ASRRequest):
 input_mode:str='auto'
 recommendation_mode:str='ai'
 transcript:str=Field(default='',max_length=ca.MAX_SUB)
 caption_language:str='id'
 allow_remote_audio:bool=False
 preset:str='viral'
 goal:str=Field(default='',max_length=2000)
 minimum:int=20
 maximum:int=60
 count:int=5
 model:str=Field(max_length=64)
def smart_worker(jid,q,path,duration,remote,a,b):
 def cancelled():
  with smart_lock:return smart_jobs[jid]['cancel']
 def notify(**fields):
  with smart_lock:smart_jobs[jid].update(fields)
 def fetch_captions():
  return smartyt.fetch_captions(path,duration,q.caption_language)
 try:
  notify(status='running')
  out=smart.run_pipeline(ROOT,path,duration,q,remote,a,b,fetch_captions,cancelled,notify)
  with smart_lock:
   entry=smart_jobs[jid]
   stopped=entry['cancel'] or out is None
   entry.update(status='cancelled' if stopped else 'completed',phase='done',
                output=None if stopped else out,finished=time.monotonic())
 except Exception as exc:
  with smart_lock:
   entry=smart_jobs[jid]
   entry.update(status='cancelled' if entry['cancel'] else 'failed',phase='done',
      error=str(exc)[:350] if isinstance(exc,ValueError) else 'Smart Analysis gagal',
      output=None,finished=time.monotonic())
 finally:model_lock.release()
@app.post('/api/analysis/smart-start')
def analysis_smart_start(q:SmartAnalysisRequest):
 path,_,duration=source(q.source_id)
 remote=path.startswith('https://')
 if remote:path=youtube_url(path)
 try:a,b=smart.validate(q,duration)
 except ValueError as exc:raise HTTPException(400,str(exc))
 if not model_lock.acquire(blocking=False):raise HTTPException(409,'Analisis/transkripsi masih berjalan')
 jid=uuid.uuid4().hex
 try:
  with smart_lock:
   while len(smart_jobs)>=4:smart_jobs.pop(next(iter(smart_jobs)))
   smart_jobs[jid]=dict(source_id=q.source_id,status='queued',phase='queued',
      current=0,processed=0,total=0,validated=0,failed_batches=0,cancel=False,
      transcript=None,transcript_origin=None,output=None,started=time.monotonic(),
      render_started=False)
  threading.Thread(target=smart_worker,args=(jid,q,path,duration,remote,a,b),daemon=True).start()
  return dict(job_id=jid,source_id=q.source_id,render_started=False)
 except Exception:
  with smart_lock:smart_jobs.pop(jid,None)
  model_lock.release()
  raise
@app.post('/api/analysis/smart-status')
def analysis_smart_status(q:LongJobRequest):
 with smart_lock:
  entry=smart_jobs.get(q.job_id)
  if not entry or entry['source_id']!=q.source_id:raise HTTPException(404,'Sesi Smart Analysis tidak ditemukan')
  result=dict(**entry,elapsed=round(time.monotonic()-entry['started'],1))
  if result['status'] in ('queued','running'):result['transcript']=None
  return result
@app.post('/api/analysis/smart-cancel')
def analysis_smart_cancel(q:LongJobRequest):
 with smart_lock:
  entry=smart_jobs.get(q.job_id)
  if not entry or entry['source_id']!=q.source_id:raise HTTPException(404,'Sesi Smart Analysis tidak ditemukan')
  if entry['status'] in ('queued','running'):entry['cancel']=True
  return dict(cancel_requested=entry['cancel'],status=entry['status'])

@app.get('/api/hardware')
def hardware_capabilities():
 from hardware_detection import get_hardware_capabilities
 return get_hardware_capabilities()

# APP-004Q: prepare once, edit locally, export without recropping.
class PrepareEdit(BaseModel):
    render:Render
    titles:list[str]=Field(min_length=1,max_length=10)

class EditClip(BaseModel):
    index:int=Field(ge=0,lt=10)
    captions:CaptionL|None=None

class GenerateEdit(BaseModel):
    clips:list[EditClip]=Field(min_length=1,max_length=10)
    logo:LogoSettings|None=None
    texts:list[TextSettings]=Field(default_factory=list,max_length=10)

class EditAudio(BaseModel):
    language:Literal['auto','id','en']='auto'

def edit_write(path,data):
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix='.writing-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(data,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)

def edit_folder(pid):
    if not re.fullmatch(r'[a-f0-9]{12}',pid):raise HTTPException(404,'Proyek tidak ditemukan')
    folder=DATA/'edit-projects'/pid
    if folder.is_symlink() or not folder.is_dir():raise HTTPException(404,'Proyek tidak ditemukan')
    return folder

def edit_project(pid):
    folder=edit_folder(pid)
    try:
        p=folder/'project.json'
        if p.is_symlink():raise ValueError('invalid')
        m=json.loads(p.read_text(encoding='utf-8'))
        if m['id']!=pid or not 1<=len(m['clips'])<=10:raise ValueError('invalid')
        for n,c in enumerate(m['clips']):
            if c['index']!=n or not (folder/f'{pid}_{n+1:03}.mp4').is_file():raise ValueError('invalid')
        return m
    except (OSError,ValueError,KeyError,TypeError):raise HTTPException(404,'Proyek belum siap atau file klip tidak lengkap')

def edit_path(pid,index):
    m=edit_project(pid)
    if not 0<=index<len(m['clips']):raise HTTPException(404,'Klip tidak ditemukan')
    file=edit_folder(pid)/f'{pid}_{index+1:03}.mp4'
    if file.is_symlink():raise HTTPException(404,'Klip tidak ditemukan')
    return m['clips'][index],file

def edit_prepare_worker(i,q,p,titles):
    j=jobs[i];folder=_edit_dirs[i]
    try:
        worker(i,q,p)
        if j['cancel'] or j['errors'] or len(j['files'])!=len(q.clips):raise ValueError('Penyiapan klip belum lengkap.')
        records=[]
        for n,(c,name,title) in enumerate(zip(q.clips,j['files'],titles)):
            check_cancel(i)
            f=folder/name
            report=j['reports'][name]
            if report['warnings'] or report['codec']!='h264' or not f.is_file():raise ValueError('Validasi klip gagal: '+str(n+1))
            r={k:report[k] for k in ('width','height','duration','size','audio')}
            r.update(index=n,title=title,start=c.start,end=c.end,encoder=report.get('encoder_actual','libx264'))
            records.append(r)
            # Thumbnails never trigger recropping; one decoded frame of the local clip.
            thumb=folder/f'{n}.jpg'
            try:validation_command(i,['ffmpeg','-nostdin','-v','error','-y','-ss',str(min(.2,r['duration']/3)),'-i',str(f),'-frames:v','1','-vf','scale=160:-2','-threads','1','-q:v','5',str(thumb)],30)
            except Exception:
                check_cancel(i);thumb.unlink(missing_ok=True)
        check_cancel(i)
        m=dict(id=i,title=source(q.source_id)[1],source_id=q.source_id,created=time.time(),ratio=q.ratio,layout=q.layout,clips=records)
        edit_write(folder/'project.json',m)
        j.update(status='completed',project_id=i,progress=100)
    except Exception as e:
        if not j['errors'] and not j['cancel']:j['errors'].append(str(e))
        j.update(status='cancelled' if j['cancel'] else 'failed',files=[],reports={})
        shutil.rmtree(folder,ignore_errors=True)
    finally:_edit_dirs.pop(i,None)

# APP-004R.2: consistent clip limits across import, queue, and prepare.
def clip_duration_issue_r2(start,end):
    d=end-start
    if not math.isfinite(d):return 'Waktu awal/akhir tidak valid'
    if d<1-1e-6:return 'Durasi kurang dari 1 detik'
    if d>180+1e-6:return f'Durasi {d:.1f} detik melebihi batas 180 detik (3 menit)'
    return ''

@app.post('/api/edit-projects/prepare')
def prepare_edit(q:PrepareEdit):
    r=q.render
    if not 1<=len(r.clips)<=10:raise HTTPException(400,f'Jumlah klip {len(r.clips)}; pilih 1–10 klip.')
    if len(q.titles)!=len(r.clips):raise HTTPException(400,'Jumlah judul tidak cocok dengan klip. Kembali ke Buat Klip.')
    _,_,duration=source(r.source_id)
    issues=[]
    for i,(c,t) in enumerate(zip(r.clips,q.titles),1):
        name=t[:100] or f'Klip {i}'
        if len(t)>300:issues.append(f'{name}: judul terlalu panjang')
        elif not 0<=c.start<c.end<=duration:issues.append(f'{name}: waktu di luar video sumber atau terbalik')
        else:
            issue=clip_duration_issue_r2(c.start,c.end)
            if issue:issues.append(f'{name}: {issue}')
    if issues:raise HTTPException(400,'Periksa klip: '+'; '.join(issues)+'. Kembali ke Buat Klip untuk mengubah waktu atau menghapus centang.')
    # No style, subtitle, logo or text ever baked into the prepared base.
    r.logo=None;r.texts=[];r.captions=None
    return _start_render(r,False,[t.strip() or f'Klip {n+1}' for n,t in enumerate(q.titles)])

@app.get('/api/edit-projects')
def edit_projects():
    result=[]
    for p in (DATA/'edit-projects').glob('*'):
        try:result.append(edit_project(p.name))
        except HTTPException:continue
    return sorted(result,key=lambda m:m['created'],reverse=True)

@app.get('/api/edit-projects/{pid}')
def read_edit_project(pid:str):return edit_project(pid)

@app.get('/api/edit-projects/{pid}/clips/{index}')
def read_edit_clip(pid:str,index:int):
    _,f=edit_path(pid,index)
    return FileResponse(f,media_type='video/mp4',headers={'Cache-Control':'private, max-age=3600'})

@app.get('/api/edit-projects/{pid}/thumb/{index}')
def read_edit_thumb(pid:str,index:int):
    edit_path(pid,index)
    f=edit_folder(pid)/f'{index}.jpg'
    if not f.is_file() or f.is_symlink():raise HTTPException(404,'Thumbnail belum tersedia')
    return FileResponse(f,media_type='image/jpeg',headers={'Cache-Control':'private, max-age=3600'})

@app.post('/api/edit-projects/{pid}/transcribe/{index}')
def transcribe_edit(pid:str,index:int,q:EditAudio):
    c,f=edit_path(pid,index)
    if not c['audio']:raise HTTPException(400,'Klip ini tidak memiliki audio.')
    cache=f.parent/f'asr-{index}-{q.language}.json'
    if cache.is_file() and not cache.is_symlink():
        try:
            r=json.loads(cache.read_text(encoding='utf-8'))
            ca.parse_subtitles(r['transcript'],round(c['duration']*1000))
            return dict(**r,cached=True)
        except (OSError,KeyError,ValueError):pass
    if not model_lock.acquire(blocking=False):raise HTTPException(409,'Mesin transkripsi sedang digunakan. Coba lagi setelah selesai.')
    try:
        # Only the saved, cropped MP4 is read. No YouTube caption, source URL or download.
        info=media_info(f)
        # ASR handles PCM extraction from time zero. Bound to saved clip duration.
        end=math.floor(info['duration']*1000)/1000
        r=asr.transcribe(ROOT,str(f),info['duration'],0,end,q.language,False)
        ca.parse_subtitles(r['transcript'],round(c['duration']*1000))
        result=dict(transcript=r['transcript'],origin='local_clip_audio')
        edit_write(cache,result)
        return dict(**result,cached=False)
    except (ValueError,OSError) as e:raise HTTPException(400,str(e))
    finally:model_lock.release()

def edit_validate(q,pid):
    if len(set(c.index for c in q.clips))!=len(q.clips):raise ValueError('Klip duplikat')
    resolve_logo(q.logo);text_layers(q)
    records=[]
    for c in q.clips:
        m,f=edit_path(pid,c.index)
        info=media_info(f)
        if info['codec']!='h264' or (info['width'],info['height'])!=(m['width'],m['height']) or abs(info['duration']-m['duration'])>.5:raise ValueError('File klip berubah: '+str(c.index+1))
        body=Render(source_id=pid,clips=[Clip(start=0,end=info['duration'])],ratio='original',layout='fit',logo=q.logo,texts=q.texts,captions=c.captions)
        verify_l(body,info['duration'],False)
        records.append((body,info,f,m['title'],m.get('encoder','libx264')))
    return records

def edit_encode(i,q,info,f,tmp,folder,c,preferred):
    from render_fallback import ffmpeg_failure
    j=jobs[i]
    # Reuse the encoder that successfully prepared this clip; CPU is the bounded fallback.
    available=[preferred,'libx264'] if preferred in ('h264_nvenc','h264_qsv') else ['libx264']
    def event(entry):
        if entry['status']=='running':j.update(encoder_actual=entry['encoder'],progress=0)
        validation_log(i,'EDITOR ENCODER | '+json.dumps(entry,ensure_ascii=True))
    def attempt(encoder,n):
        opts={'libx264':['-preset','fast','-crf','18','-pix_fmt','yuv420p'],
              'h264_nvenc':['-preset','p4','-rc','vbr','-cq','18','-b:v','0','-pix_fmt','yuv420p'],
              'h264_qsv':['-preset','veryfast','-global_quality','18','-pix_fmt','nv12']}[encoder]
        args=['ffmpeg','-nostdin','-y','-i',str(f),'-map','0:v:0','-map','0:a:0?','-c:v',encoder,*opts,'-c:a','copy','-movflags','+faststart','-progress','pipe:1','-nostats',str(tmp)]
        args=compose(args,resolve_logo(q.logo),width=info['width'],height=info['height'])
        if q.texts or q.captions:args=append_text(args,mix_l(q,c,folder,DATA/'fonts',info))
        with tempfile.TemporaryFile(mode='w+b',dir=folder) as stderr:
            proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=stderr,cwd=folder,text=True,encoding='utf-8',errors='replace',start_new_session=os.name!='nt')
            processes[i]=proc;deadline=time.monotonic()+max(300,info['duration']*30)
            lines=queue.Queue()
            def reader():
                try:
                    for line in proc.stdout:lines.put(line)
                finally:lines.put(None)
            threading.Thread(target=reader,daemon=True).start()
            try:
                while True:
                    check_cancel(i)
                    if time.monotonic()>deadline:raise ValueError('Batas waktu ekspor terlampaui.')
                    try:line=lines.get(timeout=.25)
                    except queue.Empty:continue
                    if line is None:break
                    if line.startswith('out_time_us='):
                        try:j['progress']=max(0,min(99,100*int(line.split('=')[1])/1e6/info['duration']))
                        except ValueError:pass
                while proc.poll() is None:
                    check_cancel(i)
                    if time.monotonic()>deadline:raise ValueError('Batas waktu ekspor terlampaui.')
                    time.sleep(.1)
                check_cancel(i)
                if proc.returncode:
                    stderr.flush();stderr.seek(0,2);size=stderr.tell();stderr.seek(max(0,size-65536))
                    detail=stderr.read().decode('utf-8',errors='replace')
                    validation_log(i,detail[-4000:])
                    raise ffmpeg_failure(dict(encoder=encoder,exit_code=proc.returncode,stderr=detail,truncated=size>65536),encoder)
            finally:
                if proc.poll() is None:stop_process(proc)
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
                processes.pop(i,None)
        return True
    actual,_=run_with_fallback('auto',available,set(),j.setdefault('encoder_attempts',[]),j['current'],attempt,lambda:check_cancel(i),event)
    return actual

def edit_generate_worker(i,records):
    j=jobs[i];created=[]
    with queue_lock:
        try:
            for n,(q,info,f,title,preferred) in enumerate(records,1):
                check_cancel(i)
                j.update(status='processing',current=n,progress=0)
                started=time.monotonic();c=q.clips[0];name=f'{i}_{n:03}.mp4';dest=DATA/'exports'/name
                tmp=dest.with_suffix('.part.mp4')
                with tempfile.TemporaryDirectory(prefix='edit-export-',dir=DATA) as folder:
                    try:
                        if not (q.logo or q.texts or q.captions):
                            # Already framed at final resolution: publish identical video bytes.
                            with f.open('rb') as inp,tmp.open('wb') as out:
                                while chunk:=inp.read(1024*1024):
                                    check_cancel(i);out.write(chunk)
                            encoder='copy'
                        else:
                            encoder=edit_encode(i,q,info,f,tmp,folder,c,preferred)
                        check_cancel(i)
                        report=quality_report(tmp,info,q,c,started)
                        if report['warnings'] or report['codec']!='h264' or (report['width'],report['height'])!=(info['width'],info['height']):raise ValueError('Validasi ekspor gagal.')
                        report.update(title=title,encoder_actual=encoder,prepared_source=True)
                        tmp.replace(dest)
                        try:save_report(name,report)
                        except Exception:dest.unlink(missing_ok=True);raise
                        created.append(name);j['files'].append(name);j['reports'][name]=report;j.update(encoder_actual=encoder,progress=100)
                    finally:tmp.unlink(missing_ok=True)
            j.update(status='completed',progress=100)
        except Exception as e:
            if not j['cancel']:j['errors'].append(str(e))
            # Successfully exported earlier clips are kept and shown; no partial current file.
            j['status']='cancelled' if j['cancel'] else 'failed'

@app.post('/api/edit-projects/{pid}/generate')
def edit_generate(pid:str,q:GenerateEdit):
    try:records=edit_validate(q,pid)
    except (ValueError,OSError,subprocess.SubprocessError) as e:raise HTTPException(400,str(e))
    i=uuid.uuid4().hex[:12]
    jobs[i]=dict(status='pending',encoder_actual='local',encoder_attempts=[],current=0,total=len(records),progress=0,errors=[],files=[],reports={},cancel=False)
    threading.Thread(target=edit_generate_worker,args=(i,records),daemon=True).start()
    return {'id':i}

# APP-004R: Gemini copy/paste, no local AI recommendation request.
class GeminiImportR(BaseModel):
 source_id:str=Field(min_length=1,max_length=64)
 text:str=Field(min_length=1,max_length=500000)
 count:int=Field(default=5,ge=1,le=10)

# APP-004R.1: JSON priority and Markdown compatibility.
def gemini_markdown_r1(text):
 """Extract only recommendation sections; require real start AND ending timestamps."""
 text=re.sub(r'\\([#*_.!()\[\]\\-])',r'\1',text)
 text=re.sub(r'\\[ \t]*\r?\n','\n',text)
 title_re=r'(?im)^[ \t]*(?:#{1,6}[ \t]*)?(?:[^\w\n]*[ \t]*)?rekomendasi[ \t]+(?:potongan|klip|shorts?)\b[^\n]*'
 match=re.search(title_re,text)
 if not match:raise ValueError('Belum ada JSON atau bagian rekomendasi yang dikenali. Salin instruksi perbaikan JSON ke Gemini lalu tempel jawaban barunya.')
 section=re.split(r'(?im)^[ \t]*(?:#{1,6}[ \t]*)?(?:[^\w\n]*[ \t]*)?(?:catatan strategi|strategi konten|aturan penting)\b',text[match.end():],maxsplit=1)[0]
 headers=list(re.finditer(r'(?im)^[ \t]*(?:#{1,6}[ \t]*)?(?:\d+[.)][ \t]*)?(?:[-*]+[ \t]*)*(?:potongan|klip)[ \t]+\d+\b[^\n]*',section))
 if not headers:return [],['Tidak ditemukan daftar Klip/Potongan bernomor.']
 time_re=r'(?<![\d:])\d{1,4}:\d{2}(?::\d{2})?(?:\.\d{1,3})?(?![\d:])'
 def without_links(v):
  v=re.sub(r'\[([^\[\]\n]+)\]\(https?://[^\s)]+\)',r'\1',v,flags=re.I)
  v=re.sub(r'https?://[^\s)]+','',v)
  return v
 def ts(v):
  out=[]
  for m in re.findall(time_re,without_links(v)):
   try:out.append((seconds(m),m))
   except ValueError:continue
  return out
 def plain(v):
  v=without_links(v)
  v=re.sub(r'\[\s*'+time_re+r'\s*\]', '',v)
  v=re.sub(r'\(\s*'+time_re+r'\s*\)', '',v)
  v=re.sub(time_re,'',v)
  return re.sub(r'[*#\x60\[\]]','',v).strip(' \t—–-:()“”"')
 data=[];errors=[]
 for i,h in enumerate(headers):
  block=section[h.end():(headers[i+1].start() if i+1<len(headers) else len(section))]
  headline=h.group()
  def field(*labels):
   p=r'(?im)^[ \t]*(?:[-*]+[ \t]*)*(?:'+('|'.join(labels))+r')[ \t*]*[:：][ \t*]*(.+)$'
   m=re.search(p,block)
   return m.group(1).strip() if m else ''
  hook=field('hook','pembuka')
  ending=field('ending ideal','ending','penutup','payoff')
  reason=field('alasan kuat','alasan','ringkasan','deskripsi')
  timefield=field('timecode','time','waktu','rentang','durasi')
  explicit_start=field('start','mulai','awal')
  explicit_end=field('end','selesai','akhir')
  range_match=re.search(PAT,without_links(timefield or headline),re.I)
  if range_match:
   a,b=range_match.group(1),range_match.group(2)
  else:
   starts=ts(explicit_start) if explicit_start else ts(headline)+ts(timefield)+ts(hook)
   ends=ts(explicit_end) if explicit_end else ts(ending)
   if not starts or not ends:
    errors.append(f'Klip {i+1}: waktu awal atau akhir tidak tersedia. Minta JSON dari Gemini.');continue
   a=min(starts)[1];b=max(ends)[1]
  label=re.sub(r'(?i)^.*?(?:potongan|klip)[ \t]+\d+\b','',headline,count=1)
  label=plain(label) or plain(field('judul')) or f'Klip {i+1}'
  data.append(dict(start=a,end=b,title=label,hook=plain(hook),ending=plain(ending),reason=plain(reason)))
 return data,errors


# APP-004R.3: Gemini access diagnostic.
def gemini_import_r(text,duration,count,max_clip_seconds=180):
 """Read only explicit recommendations, never example timeline/highlight rows."""
 status=re.match(r'\s*(?:[*#]+\s*)?STATUS VIDEO\s*[:：]\s*(.{1,1000})',text,re.I)
 if status:
  raise ValueError('Gemini belum memberikan rekomendasi. '+status.group(1).strip()[:800]+' Periksa pesan Gemini atau coba instruksi cek ulang.')
 errors=[];out=[];seen=set()
 marker=re.search(r'KLIP_JSON_BEGIN(?:\*\*|\x60)?\s*(.*?)\s*(?:\*\*|\x60)?KLIP_JSON_END',text,re.S)
 if marker:
  payload=re.sub(r'^\s*\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60\s*$','',marker.group(1),flags=re.I)
  try:data=json.loads(payload)
  except ValueError:raise ValueError('Blok JSON Gemini rusak. Minta Gemini mengirim ulang blok KLIP_JSON_BEGIN sampai KLIP_JSON_END.')
  if not isinstance(data,list):raise ValueError('Format Gemini harus berupa daftar klip.')
 elif 'KLIP_JSON_BEGIN' in text or 'KLIP_JSON_END' in text:
  raise ValueError('Blok Gemini belum lengkap. Salin seluruh jawaban.')
 elif text.strip().startswith(('[',chr(96))):
  try:data=json.loads(re.sub(r'^\s*\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60\s*$','',text.strip(),flags=re.I))
  except ValueError:raise ValueError('JSON tidak valid. Salin jawaban lengkap atau daftar JSON.')
  if not isinstance(data,list):raise ValueError('JSON harus berupa daftar klip.')
 else:
  data,notes=gemini_markdown_r1(text)
  errors.extend(notes)
 if len(data)>100:raise ValueError('Terlalu banyak rekomendasi. Maksimum 10 klip.')
 def clean(value,limit):
  return re.sub(r'[\x00-\x1f]+',' ',value).strip()[:limit] if isinstance(value,str) else ''
 for i,item in enumerate(data,1):
  try:
   if not isinstance(item,dict):raise ValueError('baris bukan objek')
   def t(v):
    if not isinstance(v,str) or not re.fullmatch(r'\d{1,4}:\d{2}(?::\d{2})?(?:\.\d{1,3})?',v):raise ValueError('timestamp harus MM:SS atau HH:MM:SS')
    return seconds(v)
   start,end=t(item.get('start')),t(item.get('end'))
   if not 0<=start<end<=duration:raise ValueError('rentang di luar durasi atau terbalik')
   if (start,end) in seen:raise ValueError('duplikat')
   if len(out)>=count:raise ValueError('melebihi jumlah pilihan')
   seen.add((start,end))
   title=clean(item.get('title'),160) or f'Klip {i}'
   issue=clip_duration_issue_r2(start,end) if max_clip_seconds==180 else ('Durasi kurang dari 1 detik' if end-start<1 else f'Durasi {end-start:.1f} detik melebihi batas {max_clip_seconds} detik' if end-start>max_clip_seconds else '')
   if issue:errors.append(f'{title}: {issue}. Tidak dicentang; ubah waktu jika ingin menyimpan.')
   out.append(dict(start=start,end=end,title=title,hook=clean(item.get('hook'),400),ending=clean(item.get('ending'),400),reason=clean(item.get('reason'),500),selected=not bool(issue)))
  except (ValueError,TypeError) as e:errors.append(f'Klip {i}: {e}')
 if not out:raise ValueError('Tidak ada rekomendasi valid. '+('; '.join(errors[:5]) if errors else 'Gemini mengirim daftar kosong, bukan klip siap pakai. Klik Salin instruksi cek ulang Gemini dan kirim di percakapan yang sama untuk mengetahui kendalanya.'))
 return dict(clips=out,errors=errors)

@app.post('/api/gemini-import')
def gemini_import(q:GeminiImportR):
 _,_,duration=source(q.source_id)
 try:return gemini_import_r(q.text,duration,q.count)
 except ValueError as e:raise HTTPException(400,str(e))

def caption_face_r(cap,fonts):
 if not cap.font_id:return None,'Liberation Sans',False,False
 p=Path(fonts)/cap.font_id
 if not p.is_file():raise ValueError('Font subtitle tidak ditemukan. Pilih font yang tersedia.')
 try:
  from fontTools.ttLib import TTFont
  with TTFont(p) as f:
   family=f['name'].getDebugName(16) or f['name'].getDebugName(1)
   style=f['name'].getDebugName(17) or f['name'].getDebugName(2) or ''
   if not family or len(family)>120 or re.search(r'[,\\{}\x00-\x1f]',family):raise ValueError('Nama font tidak kompatibel')
   flags=f['OS/2'].fsSelection if 'OS/2' in f else 0
   weight=f['OS/2'].usWeightClass if 'OS/2' in f else 400
   return p,family,weight>=600 or bool(flags&32) or 'bold' in style.lower(),bool(flags&1) or 'italic' in style.lower() or 'oblique' in style.lower()
 except Exception as e:raise ValueError('Font subtitle tidak kompatibel.') from e

from akc_v2 import register as register_akc_v2
register_akc_v2(app, globals())
app.mount('/',StaticFiles(directory=ROOT/'static',html=True),name='ui')
