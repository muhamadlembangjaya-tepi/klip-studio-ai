"""AutoKlipCuan V2: lightweight, optional workspace on the existing local server."""
import hashlib,json,math,os,re,shutil,subprocess,tempfile,threading,uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field

RATIOS={'9:16':(1080,1920),'16:9':(1920,1080),'1:1':(1080,1080),'4:5':(1080,1350)}
class Range(BaseModel):
    source_id:str
    start:float
    end:float
class Import(BaseModel):
    source_id:str
    text:str=Field(min_length=1,max_length=500000)
    count:int=Field(default=10,ge=1,le=10)
class Media(Range):
    language:Literal['auto','id','en']='id'
class Keyframe(BaseModel):
    t:float=Field(ge=0,le=180)
    x:float=Field(ge=0,le=100)
    y:float=Field(ge=0,le=100)
    zoom:float=Field(ge=1,le=3)
class Settings(Media):
    ratio:Literal['9:16','16:9','1:1','4:5','original']='9:16'
    layout:Literal['crop','fit','blur','gaming']='crop'
    x:float=Field(default=50,ge=0,le=100)
    y:float=Field(default=50,ge=0,le=100)
    zoom:float=Field(default=1,ge=1,le=3)
    gaming:dict|None=None
    keyframes:list[Keyframe]=Field(default_factory=list,max_length=24)
    key_mode:Literal['hold','smooth']='hold'
    caption_anim:Literal['highlight','pop','bounce','fade','none']='highlight'
    hook_font_id:str=Field(default='',pattern=r'^(?:[a-f0-9]{64}\.(?:ttf|otf))?$')
    hook:str=Field(default='',max_length=160)
    hook_style:Literal['none','headline','card','accent']='none'
    hook_seconds:float=Field(default=3,ge=.2,le=180)
    subtitle:str=Field(default='',max_length=200000)
    caption_style:Literal['lime','gold','rose','aqua','plain']='lime'
    caption_font:Literal['bold','regular','italic']='bold'
    caption_font_id:str=Field(default='',pattern=r'^(?:[a-f0-9]{64}\.(?:ttf|otf))?$')
    caption_y:int=Field(default=70,ge=15,le=88)
    caption_size:int=Field(default=5,ge=3,le=7)
    caption_words:int=Field(default=4,ge=1,le=5)
    resolution:Literal[720,1080]=1080
    encoder:Literal['auto','libx264','h264_nvenc','h264_qsv']='auto'
    volume:float=Field(default=1,ge=0,le=2)
    logo_id:str=Field(default='',pattern=r'^(?:[a-f0-9]{32}\.(?:png|jpg|jpeg))?$')
class Batch(BaseModel):
    clips:list[Settings]=Field(min_length=1,max_length=10)

def register(app,g):
    from akc_rc2 import extract,expr,animate_ass
    data=g['DATA']; cache=data/'v2-cache'; cache.mkdir(exist_ok=True)
    gate=threading.Lock()
    font_root=g['ROOT']/'static'/'akc-fonts'
    manifest=font_root/'manifest.json'
    if manifest.is_file():
        for r in json.loads(manifest.read_text(encoding='utf8')):
            f=font_root/r['path']
            if f.is_file() and hashlib.sha256(f.read_bytes()).hexdigest()==r['sha256']:
                if 'plusjakartasans' not in r['path']:g['install_font'](data/'fonts',f.read_bytes(),f.name)

    def checked(q):
        p,title,d=g['source'](q.source_id)
        if not math.isfinite(q.start) or not math.isfinite(q.end) or not 0<=q.start<q.end<=d or q.end-q.start>180 or q.end-q.start<1:
            raise HTTPException(400,'Rentang klip harus 1–180 detik dan di dalam video.')
        return p,title,d
    def key(p,a,b):
        return hashlib.sha256(f'{p}|{a:.3f}|{b:.3f}|1080'.encode()).hexdigest()
    def lookup(p,a,b):
        for meta in cache.glob('*.json'):
            try:
                m=json.loads(meta.read_text()); f=meta.with_suffix('.mp4')
                if m['url']==p and m['start']<=a and m['end']>=b and f.is_file():return str(f),a-m['start'],m['id']
            except (ValueError,OSError,KeyError):continue
        return None
    def material(i,q):
        p,_,d=checked(q)
        if not p.startswith('https://'):
            if not Path(p).is_file():raise ValueError('Video lokal tidak ditemukan')
            return p,q.start,None
        found=lookup(p,q.start,q.end)
        if found:return found
        # Source-clock buffer allows nearby edits without another download.
        a=max(0,math.floor(q.start-5)); b=min(d,math.ceil(q.end+5)); k=key(p,a,b)
        with tempfile.TemporaryDirectory(dir=cache) as td:
            f=g['partial'](i,p,SimpleNamespace(start=a,end=b),Path(td),1080,require_audio=False)
            # Browser-friendly remux is possible for AVC/AAC; other codecs are retained in source cache.
            target=cache/(k+'.mp4')
            shutil.copyfile(f,target.with_suffix('.part'))
            target.with_suffix('.part').replace(target)
            m={'url':p,'start':a,'end':b,'id':k}
            (cache/(k+'.tmp')).write_text(json.dumps(m),encoding='utf8')
            (cache/(k+'.tmp')).replace(cache/(k+'.json'))
        return str(target),q.start-a,k
    def job(fn,total=1):
        if not gate.acquire(False):raise HTTPException(409,'Workspace V2 sedang bekerja. Tunggu atau batalkan.')
        i=uuid.uuid4().hex[:12]
        g['jobs'][i]=dict(status='pending',progress=0,current=0,total=total,files=[],errors=[],reports={},cancel=False,detail='Menyiapkan')
        def run():
            j=g['jobs'][i]
            try:
                fn(i,j)
                j.update(status='cancelled' if j['cancel'] else 'completed',progress=100 if not j['cancel'] else j['progress'])
            except Exception as e:j.update(status='cancelled' if j['cancel'] else 'failed',errors=[str(e)])
            finally:gate.release()
        threading.Thread(target=run,daemon=True).start()
        return {'id':i}
    @app.get('/')
    @app.get('/index.html')
    def studio_home():return FileResponse(g['ROOT']/'static'/'v2.html')
    @app.get('/legacy')
    def legacy_home():return FileResponse(g['ROOT']/'static'/'index.html')
    def import_meta(q):
        _,_,duration=g['source'](q.source_id)
        return extract(q.text,g,duration,q.count)
    @app.post('/api/v2/import')
    def parse(q:Import):
        try:return import_meta(q)
        except ValueError as e:raise HTTPException(400,str(e))
    @app.post('/api/v2/prepare')
    def prepare(q:Range):
        checked(q)
        def work(i,j):
            p,offset,k=material(i,q)
            j['media']={'url':'/api/v2/cache/'+k if k else '/api/video/'+q.source_id,'offset':offset,'info':g['media_info'](p)}
        return job(work)
    @app.get('/api/v2/cache/{k}')
    def get_cache(k:str):
        p=cache/(k+'.mp4')
        if not re.fullmatch('[a-f0-9]{64}',k) or not p.is_file():raise HTTPException(404)
        return FileResponse(p,media_type='video/mp4')
    @app.post('/api/v2/asr')
    def transcribe(q:Media):
        checked(q)
        def work(i,j):
            p,offset,_=material(i,q)
            g['check_cancel'](i)
            m=g['media_info'](p)
            if not m['audio']:raise ValueError('Video tidak memiliki audio')
            ck=hashlib.sha256(f'{p}|{offset:.3f}|{q.end-q.start:.3f}|{q.language}|{Path(p).stat().st_mtime_ns}'.encode()).hexdigest()
            f=cache/('asr-'+ck+'.vtt')
            if f.exists():j['transcript']=f.read_text(encoding='utf8');return
            if not g['model_lock'].acquire(False):raise ValueError('ASR sedang digunakan')
            try:
                j.update(status='processing',detail='Transkripsi audio lokal (tanpa crop)')
                r=g['asr'].transcribe(g['ROOT'],p,m['duration'],offset,min(m['duration'],offset+q.end-q.start),q.language,False)
                g['check_cancel'](i)
                rows=g['ca'].parse_subtitles(r['transcript'],round(m['duration']*1000))
                lines=['WEBVTT','']
                for row in rows:
                    a=max(0,row['start_ms']-round(offset*1000));b=min(round((q.end-q.start)*1000),row['end_ms']-round(offset*1000))
                    if b>a:lines.extend([g['asr'].timestamp(a)+' --> '+g['asr'].timestamp(b),row['text'],''])
                j['transcript']='\n'.join(lines);f.write_text(j['transcript'],encoding='utf8')
            finally:g['model_lock'].release()
        return job(work)
    def encode(i,j,q,n):
        p,offset,_=material(i,q);info=g['media_info'](p);dur=q.end-q.start
        w,h=RATIOS.get(q.ratio,(info['width'],info['height']))
        if q.ratio=='original':
            factor=min(1,q.resolution/min(w,h));w,h=2*max(1,round(w*factor/2)),2*max(1,round(h*factor/2))
        elif q.resolution==720:w,h=2*round(w/3),2*round(h/3)
        else:w,h=2*(w//2),2*(h//2)
        with tempfile.TemporaryDirectory(dir=data) as td:
            folder=Path(td); dest=data/'exports'/f'{i}_{n:03}.mp4';tmp=dest.with_suffix('.part.mp4')
            graph=''; vf=[]
            if q.layout=='gaming':
                if q.ratio!='9:16':raise ValueError('Gaming hanya 9:16')
                gaming=g['validate_gaming'](q.gaming)
                from ai_engine.gaming_split import split_graph
                graph=split_graph(gaming,'base')
                vf.append(f'scale={w}:{h}')
            elif q.layout=='blur':
                graph=(f'[0:v:0]split=2[bg0][fg0];[bg0]scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2,crop={w}:{h},boxblur=20:2[bg];'
                       f'[fg0]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[base]')
                vf.append('null')
            elif q.layout=='fit':
                vf.append(f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1')
            else:
                if q.keyframes:
                    z=expr(q.keyframes,'zoom',q.zoom,q.key_mode,dur);x=expr(q.keyframes,'x',q.x,q.key_mode,dur);y=expr(q.keyframes,'y',q.y,q.key_mode,dur)
                    vf.append(f"scale=w='2*ceil({w}*({z})/2)':h='2*ceil({h}*({z})/2)':eval=frame:force_original_aspect_ratio=increase:force_divisible_by=2,crop={w}:{h}:x='(iw-ow)*({x})/100':y='(ih-oh)*({y})/100',setsar=1")
                else:
                    z=q.zoom; rw=2*math.ceil(w*z/2);rh=2*math.ceil(h*z/2)
                    vf.append(f'scale={rw}:{rh}:force_original_aspect_ratio=increase:force_divisible_by=2,crop={w}:{h}:(iw-ow)*{q.x/100}:(ih-oh)*{q.y/100},setsar=1')
            if q.subtitle.strip():
                cap=g['CaptionL'](raw=q.subtitle,style=q.caption_style,font=q.caption_font,font_id=q.caption_font_id,y=q.caption_y,size=q.caption_size,words=q.caption_words)
                rows=g['ca'].parse_subtitles(q.subtitle,round(dur*1000))
                if not rows:raise ValueError('Subtitle tidak memiliki cue valid')
                fake=SimpleNamespace(captions=cap,ratio='original')
                ass=g['write_l'](fake,SimpleNamespace(start=0,end=dur),folder,data/'fonts',{'width':w,'height':h})
                if ass:
                    animate_ass(folder/'captions.ass',q.caption_anim);vf.append(ass)
            if q.hook_style!='none' and q.hook.strip():
                clean=q.hook.translate(str.maketrans({'{':'(', '}':')','\\':'／','\n':' ','\r':' '}))
                size=round(min(w*.065,h*.07)); color='&H002BFFCC' if q.hook_style=='accent' else '&H00FFFFFF'
                border=3 if q.hook_style=='card' else 1
                family='Arial';hook_filter='ass=hook.ass'
                if q.hook_font_id:
                    asset,family,_,_=g['caption_face_r'](SimpleNamespace(font_id=q.hook_font_id),data/'fonts')
                    fontdir=folder/'hookfonts';fontdir.mkdir();shutil.copyfile(asset,fontdir/asset.name)
                    hook_filter+=':fontsdir=hookfonts'
                ass=f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Hook,{family},{size},{color},{color},&H00101820,&H80101820,-1,0,0,0,100,100,0,0,{border},3,1,8,30,30,{round(h*.10)},1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,{g['stamp'](round(min(dur,q.hook_seconds)*100))},Hook,,0,0,0,,{clean}
"""
                (folder/'hook.ass').write_text(ass,encoding='utf8');vf.append(hook_filter)
            graph=(graph+';[base]' if graph else '[0:v:0]')+','.join(vf)+'[v]'
            cmd=['ffmpeg','-nostdin','-y','-ss',str(offset),'-i',p]
            output_label='[v]'
            if q.logo_id:
                logo=g['resolve_logo'](g['LogoSettings'](asset_id=q.logo_id))
                cmd+=['-i',logo.path]
                graph+=f';[1:v]scale={max(2,round(w*.15))}:-1[logo];[v][logo]overlay=W-w-W*.04:H*.04[vout]'
                output_label='[vout]'
            cmd+=['-t',str(dur),'-filter_complex_threads','1','-filter_complex',graph,'-map',output_label,'-map','0:a:0?','-af',f'volume={q.volume}','-c:a','aac','-b:a','160k','-pix_fmt','yuv420p','-movflags','+faststart']
            encoders=['h264_nvenc','h264_qsv','libx264'] if q.encoder=='auto' else list(dict.fromkeys([q.encoder,'libx264']))
            try:
                for encoder in encoders:
                    g['check_cancel'](i);j.update(status='processing',detail='Export '+encoder,progress=0)
                    opts={'h264_nvenc':['-preset','p4','-cq','21'],'h264_qsv':['-global_quality','22'],'libx264':['-preset','veryfast','-crf','19']}[encoder]
                    with (data/'exports'/f'{i}.log').open('a',encoding='utf8') as log:
                        proc=subprocess.Popen(cmd+['-c:v',encoder,*opts,'-progress','pipe:1','-nostats',str(tmp)],cwd=folder,stdout=subprocess.PIPE,stderr=log,text=True,start_new_session=os.name!='nt')
                        g['processes'][i]=proc
                        try:
                            for line in proc.stdout:
                                g['check_cancel'](i)
                                if line.startswith('out_time_us='):
                                    try:j['progress']=min(99,max(0,100*int(line.split('=')[1])/1e6/dur))
                                    except ValueError:pass
                            rc=proc.wait()
                        finally:
                            if proc.poll() is None:g['stop_process'](proc)
                            g['processes'].pop(i,None)
                    g['check_cancel'](i)
                    if rc==0:break
                    tmp.unlink(missing_ok=True)
                else:raise ValueError('FFmpeg gagal. Periksa log '+i+'.log')
                m=g['media_info'](tmp)
                if (m['width'],m['height'])!=(w,h) or abs(m['duration']-dur)>1 or (info['audio'] and not m['audio']):raise ValueError('QC output gagal')
                tmp.replace(dest);j['files'].append(dest.name);j['reports'][dest.name]={**m,'encoder_actual':encoder,'start':q.start,'end':q.end}
            finally:tmp.unlink(missing_ok=True)
    @app.post('/api/v2/export')
    def export(q:Batch):
        for c in q.clips:checked(c)
        def work(i,j):
            for n,c in enumerate(q.clips,1):
                g['check_cancel'](i);j['current']=n;encode(i,j,c,n)
        return job(work,len(q.clips))
