"""AutoKlipCuan V2: lightweight, optional workspace on the existing local server."""
import hashlib,html,json,math,os,re,shutil,subprocess,tempfile,threading,uuid,time
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field

MAX_CLIP_SECONDS=600
RATIOS={'9:16':(1080,1920),'16:9':(1920,1080),'1:1':(1080,1080),'4:5':(1080,1350)}
class Range(BaseModel):
    source_id:str
    start:float
    end:float
class Import(BaseModel):
    source_id:str
    text:str=Field(min_length=1,max_length=500000)
    count:int=Field(default=10,ge=1,le=10)
    max_clip_seconds:Literal[180,600]=180
class Media(Range):
    language:Literal['auto','id','en']='id'
class Keyframe(BaseModel):
    t:float=Field(ge=0,le=MAX_CLIP_SECONDS)
    x:float=Field(ge=0,le=100)
    y:float=Field(ge=0,le=100)
    zoom:float=Field(ge=1,le=3)
    transition:Literal['hold','smooth','ease']|None=None
class Focus(Range):
    ratio:Literal['9:16','16:9','1:1','4:5','original']='9:16'
    target:Literal['auto','left','right']='auto'
class WordTiming(BaseModel):
    start_ms:int=Field(ge=0,le=600000)
    end_ms:int=Field(ge=0,le=600000)
    text:str=Field(min_length=1,max_length=2000)
class WordCue(BaseModel):
    start_ms:int=Field(ge=0,le=600000)
    end_ms:int=Field(ge=0,le=600000)
    text:str=Field(min_length=1,max_length=2000)
    words:list[WordTiming]=Field(max_length=2000)
class Settings(Media):
    ratio:Literal['9:16','16:9','1:1','4:5','original']='9:16'
    layout:Literal['crop','fit','blur','gaming','square']='crop'
    x:float=Field(default=50,ge=0,le=100)
    y:float=Field(default=50,ge=0,le=100)
    zoom:float=Field(default=1,ge=1,le=3)
    gaming:dict|None=None
    keyframes:list[Keyframe]=Field(default_factory=list,max_length=24)
    key_mode:Literal['hold','smooth']='hold'
    caption_anim:Literal['highlight','pop','bounce','fade','none']='highlight'
    hook_font_id:str=Field(default='',pattern=r'^(?:[a-f0-9]{64}\.(?:ttf|otf))?$')
    hook:str=Field(default='',max_length=160)
    hook_style:Literal['none','headline','card','accent','label_putih','stempel_merah','balas_komentar','zoom_tabrak','bar_penasaran','judul_sinematik']='none'
    hook_x:float=Field(default=50,ge=0,le=100)
    hook_y:float|None=Field(default=None,ge=0,le=100)
    hook_scale:float=Field(default=1,ge=.4,le=2.5)
    hook_sfx:bool=True
    hook_comment_verified:bool=False
    hook_seconds:float=Field(default=3,ge=.2,le=MAX_CLIP_SECONDS)
    subtitle:str=Field(default='',max_length=200000)
    word_cues:list[WordCue]=Field(default_factory=list,max_length=3000)
    caption_style:Literal['lime','gold','rose','aqua','plain','pop_kuning','minimal_bersih','kotak_ungu','blur_reveal','serif_aksen','karaoke_hijau','satu_kata','neon_malam']='lime'
    caption_font:Literal['bold','regular','italic']='bold'
    caption_font_id:str=Field(default='',pattern=r'^(?:[a-f0-9]{64}\.(?:ttf|otf))?$')
    caption_x:float=Field(default=50,ge=0,le=100)
    caption_y:int=Field(default=70,ge=5,le=95)
    caption_scale:float|None=Field(default=None,ge=.4,le=2.5)
    caption_size:int=Field(default=5,ge=3,le=7)
    caption_words:int=Field(default=4,ge=1,le=5)
    resolution:Literal[720,1080]=1080
    encoder:Literal['auto','libx264','h264_nvenc','h264_qsv']='auto'
    volume:float=Field(default=1,ge=0,le=2)
    logo_id:str=Field(default='',pattern=r'^(?:[a-f0-9]{32}\.(?:png|jpg|jpeg))?$')
    logo_position:Literal['top_right','top_left','bottom_right','bottom_left']='top_right'
    logo_size:float=Field(default=15,ge=5,le=50)
    logo_x:float|None=Field(default=None,ge=0,le=100)
    logo_y:float|None=Field(default=None,ge=0,le=100)
class Batch(BaseModel):
    clips:list[Settings]=Field(min_length=1,max_length=10)
    force:bool=False

def crop_filters(q,w,h,dur,expr):
    # Square foreground in the original output canvas. Crop/zoom/keyframes
    # apply to the square; subtitles, hooks and logo still use full output.
    cw,ch=(min(w,h),min(w,h)) if q.layout=='square' else (w,h)
    if q.keyframes:
        z=expr(q.keyframes,'zoom',q.zoom,q.key_mode,dur);x=expr(q.keyframes,'x',q.x,q.key_mode,dur);y=expr(q.keyframes,'y',q.y,q.key_mode,dur)
        f=f"scale=w='2*ceil({cw}*({z})/2)':h='2*ceil({ch}*({z})/2)':eval=frame:force_original_aspect_ratio=increase:force_divisible_by=2,crop={cw}:{ch}:x='(iw-ow)*({x})/100':y='(ih-oh)*({y})/100',setsar=1"
    else:
        rw=2*math.ceil(cw*q.zoom/2);rh=2*math.ceil(ch*q.zoom/2)
        f=f'scale={rw}:{rh}:force_original_aspect_ratio=increase:force_divisible_by=2,crop={cw}:{ch}:(iw-ow)*{q.x/100}:(ih-oh)*{q.y/100},setsar=1'
    if (cw,ch)!=(w,h):
        f+=f',pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black'
    return f

def square_blur_graph(q,w,h,dur,expr):
    d=min(w,h)
    # Reduced resolution background: efficient blur then upscale. Foreground retains full resolution.
    bw=max(32,2*round(w/8));bh=max(32,2*round(h/8))
    foreground=crop_filters(q,d,d,dur,expr)
    return (f'[0:v:0]split=2[sqbg0][sqfg0];[sqbg0]scale={bw}:{bh}:force_original_aspect_ratio=increase:force_divisible_by=2,'
            f'crop={bw}:{bh},boxblur=5:2,scale={w}:{h},setsar=1[sqbg];'
            f'[sqfg0]{foreground}[sqfg];[sqbg][sqfg]overlay=(W-w)/2:(H-h)/2,setsar=1[base]')

def logo_graph(q,w,h):
    ww=max(2,round(w*q.logo_size/100));hh=max(2,round(h*q.logo_size/100))
    if q.logo_x is not None and q.logo_y is not None:
        x=f"'max(0,min(W-w,W*{q.logo_x/100:.8f}-w/2))'"
        y=f"'max(0,min(H-h,H*{q.logo_y/100:.8f}-h/2))'"
    else:
        x='W*.04' if q.logo_position.endswith('left') else 'W-w-W*.04'
        y='H-h-H*.04' if q.logo_position.startswith('bottom') else 'H*.04'
    return f';[1:v]scale={ww}:{hh}:force_original_aspect_ratio=decrease,format=rgba[logo];[v][logo]overlay={x}:{y}[vout]'

def register(app,g):
    from akc_rc2 import extract,expr,animate_ass
    from akc_cache import render_key,match,store,file_stamp,digest
    from akc_motion import CAPTIONS,HOOKS,FONT_FILES,create_motion
    data=g['DATA']; cache=data/'v2-cache'; cache.mkdir(exist_ok=True)
    gate=threading.Lock()
    index=cache/'export-index'
    engine=digest({name:hashlib.sha256((g['ROOT']/name).read_bytes()).hexdigest() for name in ('akc_v2.py','akc_rc2.py','akc_cache.py','app.py','clip_analysis.py','text_composer.py','overlay_composer.py','ai_engine/gaming_split.py','akc_motion.py','static/akc-fonts/manifest.json')})
    font_root=g['ROOT']/'static'/'akc-fonts'
    manifest=font_root/'manifest.json'
    if manifest.is_file():
        for r in json.loads(manifest.read_text(encoding='utf8')):
            f=font_root/r['path']
            if f.is_file() and hashlib.sha256(f.read_bytes()).hexdigest()==r['sha256']:
                if 'plusjakartasans' not in r['path']:g['install_font'](data/'fonts',f.read_bytes(),f.name)

    def checked(q):
        p,title,d=g['source'](q.source_id)
        if not math.isfinite(q.start) or not math.isfinite(q.end) or not 0<=q.start<q.end<=d or q.end-q.start>MAX_CLIP_SECONDS or q.end-q.start<1:
            raise HTTPException(400,'Rentang klip harus 1–600 detik (maksimal 10 menit) dan di dalam video.')
        return p,title,d
    def key(p,a,b):
        return hashlib.sha256(f'{p}|{a:.3f}|{b:.3f}|1080'.encode()).hexdigest()
    def lookup(p,a,b):
        candidates=[]
        for meta in cache.glob('*.json'):
            try:
                m=json.loads(meta.read_text(encoding='utf8'));f=meta.with_suffix('.mp4')
                if m['url']==p and m['start']<=a and m['end']>=b and m['id']==meta.stem and re.fullmatch('[a-f0-9]{64}',m['id']) and f.is_file() and not f.is_symlink() and f.stat().st_size>0:
                    candidates.append((m['end']-m['start'],f,a-m['start'],m['id']))
            except (ValueError,OSError,KeyError,TypeError):continue
        for _,f,offset,k in sorted(candidates,key=lambda v:(v[0],str(v[1]))):
            try:
                info=g['media_info'](str(f))
                if info['duration']+.5>=offset+b-a:return str(f),offset,k
            except Exception:continue
        return None
    def material(i,q):
        p,_,d=checked(q)
        if not p.startswith('https://'):
            if not Path(p).is_file():raise ValueError('Video lokal tidak ditemukan')
            return p,q.start,None
        found=lookup(p,q.start,q.end)
        if found:
            g['jobs'][i]['source_cache_hits']=g['jobs'][i].get('source_cache_hits',0)+1
            return found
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
        g['jobs'][i]=dict(status='pending',progress=0,current=0,total=total,files=[],errors=[],reports={},cache_flags=[],reused_count=0,rendered_count=0,source_cache_hits=0,cancel=False,detail='Menyiapkan')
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
        return extract(q.text,g,duration,q.count,q.max_clip_seconds)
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
            model=g['ROOT']/'asr_models'/'small'
            model_stamp=[file_stamp(model/x) for x in ('model.bin','config.json','tokenizer.json','vocabulary.txt','vocabulary.json') if (model/x).is_file()]
            ck=digest({'asr':3,'source':file_stamp(p),'offset':offset,'duration':q.end-q.start,'language':q.language,'model':model_stamp,'engine':hashlib.sha256((g['ROOT']/'asr_worker.py').read_bytes()+(g['ROOT']/'asr_engine.py').read_bytes()).hexdigest()})
            f=cache/('asr-'+ck+'.json')
            if f.is_file() and not f.is_symlink():
                try:
                    cached=json.loads(f.read_text(encoding='utf8'))
                    text=cached['transcript']
                    words=[WordCue.model_validate(x).model_dump() for x in cached['word_cues']]
                    if text.startswith('WEBVTT') and '-->' in text:
                        j.update(transcript=text,word_cues=words,detail='Subtitle dari cache',asr_cache_hit=True);return
                except (OSError,UnicodeError,ValueError,KeyError,TypeError,AttributeError):pass
            if not g['model_lock'].acquire(False):raise ValueError('ASR sedang digunakan')
            try:
                j.update(status='processing',detail='Transkripsi audio lokal + timestamp kata (tanpa crop)')
                r=g['asr'].transcribe(g['ROOT'],p,m['duration'],offset,min(m['duration'],offset+q.end-q.start),q.language,False,word_timestamps=True)
                g['check_cancel'](i)
                rows=g['ca'].parse_subtitles(r['transcript'],round(m['duration']*1000))
                lines=['WEBVTT',''];word_cues=[];off=round(offset*1000);limit=round((q.end-q.start)*1000)
                evidence={(x['start_ms'],x['end_ms'],x['text']):x for x in r.get('word_cues',[])}
                for row in rows:
                    a=max(0,row['start_ms']-off);b=min(limit,row['end_ms']-off)
                    if b<=a:continue
                    lines.extend([g['asr'].timestamp(a)+' --> '+g['asr'].timestamp(b),html.escape(row['text']),''])
                    match=evidence.get((row['start_ms'],row['end_ms'],row['text']))
                    if match:
                        words=[dict(start_ms=max(a,w['start_ms']-off),end_ms=min(b,w['end_ms']-off),text=w['text']) for w in match['words']]
                        if words and all(w['start_ms']<w['end_ms'] for w in words):
                            word_cues.append(WordCue(start_ms=a,end_ms=b,text=row['text'],words=words).model_dump())
                j['transcript']='\n'.join(lines);j['word_cues']=word_cues
                if '-->' in j['transcript']:
                    temp=f.with_suffix('.tmp')
                    try:temp.write_text(json.dumps({'transcript':j['transcript'],'word_cues':word_cues},ensure_ascii=False),encoding='utf8');temp.replace(f)
                    finally:temp.unlink(missing_ok=True)
            finally:g['model_lock'].release()
        return job(work)
    @app.get('/api/v2/focus-status')
    def focus_status():
        exe=g['ROOT']/'.venv-focus'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
        ready=g['ROOT']/'.venv-focus'/'focus-ready.txt'
        return {'available':exe.is_file() and ready.is_file()}
    @app.post('/api/v2/focus')
    def focus(q:Focus):
        checked(q)
        if not focus_status()['available']:raise HTTPException(400,'Smart Focus belum terpasang. Jalankan Install-Optional-Focus.ps1.')
        def work(i,j):
            p,offset,_=material(i,q);info=g['media_info'](p)
            g['check_cancel'](i)
            w,h=RATIOS.get(q.ratio,(info['width'],info['height']))
            exe=g['ROOT']/'.venv-focus'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
            j.update(status='processing',detail='Menganalisis sampel wajah dan pergantian adegan (CPU)')
            proc=subprocess.Popen([str(exe),str(g['ROOT']/'focus_worker.py'),p,str(offset),str(q.end-q.start),f'{w}:{h}',q.target],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace',start_new_session=os.name!='nt')
            g['processes'][i]=proc;deadline=time.monotonic()+max(240,min(900,(q.end-q.start)*2))
            try:
                while True:
                    g['check_cancel'](i)
                    if time.monotonic()>deadline:raise ValueError('Smart Focus terlalu lama. Pilih klip lebih pendek.')
                    try:out,err=proc.communicate(timeout=.4);break
                    except subprocess.TimeoutExpired:continue
                g['check_cancel'](i)
                if proc.returncode:raise ValueError(err[-400:].strip() or 'Smart Focus gagal.')
                r=json.loads(out)
                keys=[Keyframe.model_validate(k).model_dump() for k in r['keyframes']]
                if not 1<=len(keys)<=24 or keys[0]['t']!=0 or any(k['t']>q.end-q.start for k in keys) or sorted({k['t'] for k in keys})!=[k['t'] for k in keys]:raise ValueError('Hasil keyframe tidak valid')
                j['focus']={**r,'keyframes':keys}
            finally:
                if proc.poll() is None:g['stop_process'](proc)
                g['processes'].pop(i,None)
        return job(work)
    def encode(i,j,q,n,force=False):
        p,offset,_=material(i,q);info=g['media_info'](p);dur=q.end-q.start
        w,h=RATIOS.get(q.ratio,(info['width'],info['height']))
        if q.ratio=='original':
            factor=min(1,q.resolution/min(w,h));w,h=2*max(1,round(w*factor/2)),2*max(1,round(h*factor/2))
        elif q.resolution==720:w,h=2*round(w/3),2*round(h/3)
        else:w,h=2*(w//2),2*(h//2)
        assets=[]
        modern=q.caption_style in CAPTIONS or q.hook_style in HOOKS
        if modern:
            for _,rel in FONT_FILES.values():
                assets.append(file_stamp(font_root/rel))
        sound=q.hook_style=='stempel_merah' and bool(q.hook.strip()) and q.hook_sfx
        impact=g['ROOT']/'static'/'motion-impact.wav'
        if sound:assets.append(file_stamp(impact))
        for asset in (q.caption_font_id,q.hook_font_id):
            if asset:
                f=data/'fonts'/asset
                if f.is_file():assets.append(file_stamp(f))
        if q.logo_id:
            logo=g['resolve_logo'](g['LogoSettings'](asset_id=q.logo_id))
            assets.append(file_stamp(logo.path))
        signature=render_key(p,offset,q.model_dump(),engine,assets)
        if not force:
            cached=match(index,data/'exports',signature,g['media_info'],w,h,dur,info['audio'] or sound)
            if cached:
                g['check_cancel'](i)
                name,report=cached;j['files'].append(name);j['reports'][name]=report;j['cache_flags'].append(True)
                j['reused_count']+=1;j.update(status='processing',progress=100,detail='Menggunakan MP4 yang sudah tersedia')
                return
        started=time.monotonic()
        with tempfile.TemporaryDirectory(dir=data) as td:
            folder=Path(td); dest=data/'exports'/f'{i}_{n:03}.mp4';tmp=dest.with_suffix('.part.mp4')
            graph=''; vf=[]
            if q.layout=='gaming':
                if q.ratio!='9:16':raise ValueError('Gaming hanya 9:16')
                gaming=g['validate_gaming'](q.gaming)
                from ai_engine.gaming_split import split_graph
                graph=split_graph(gaming,'base')
                vf.append(f'scale={w}:{h}')
            elif q.layout=='square' and w!=h:
                graph=square_blur_graph(q,w,h,dur,expr)
                vf.append('null')
            elif q.layout=='blur':
                graph=(f'[0:v:0]split=2[bg0][fg0];[bg0]scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2,crop={w}:{h},boxblur=20:2[bg];'
                       f'[fg0]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[base]')
                vf.append('null')
            elif q.layout=='fit':
                vf.append(f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1')
            else:
                vf.append(crop_filters(q,w,h,dur,expr))
            if q.subtitle.strip() and q.caption_style not in CAPTIONS:
                cap=g['CaptionL'](raw=q.subtitle,style=q.caption_style,font=q.caption_font,font_id=q.caption_font_id,y=max(15,min(88,q.caption_y)),size=q.caption_size,words=q.caption_words)
                rows=g['ca'].parse_subtitles(q.subtitle,round(dur*1000))
                if not rows:raise ValueError('Subtitle tidak memiliki cue valid')
                fake=SimpleNamespace(captions=cap,ratio='original')
                ass=g['write_l'](fake,SimpleNamespace(start=0,end=dur),folder,data/'fonts',{'width':w,'height':h})
                if ass:
                    animate_ass(folder/'captions.ass',q.caption_anim);vf.append(ass)
            if q.hook_style!='none' and q.hook_style not in HOOKS and q.hook.strip():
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
            if modern:
                motion_rows=g['ca'].parse_subtitles(q.subtitle,round(dur*1000)) if q.subtitle.strip() and q.caption_style in CAPTIONS else []
                effect=create_motion(q,motion_rows,g['ROOT'],folder,w,h,dur)
                if effect:vf.append(effect)
            graph=(graph+';[base]' if graph else '[0:v:0]')+','.join(vf)+'[v]'
            cmd=['ffmpeg','-nostdin','-y','-ss',str(offset),'-i',p]
            output_label='[v]'
            if q.logo_id:
                logo=g['resolve_logo'](g['LogoSettings'](asset_id=q.logo_id))
                cmd+=['-i',logo.path]
                graph+=logo_graph(q,w,h)
                output_label='[vout]'
            audio_args=['-map','0:a:0?','-af',f'volume={q.volume}']
            if sound:
                idx=2 if q.logo_id else 1
                cmd+=['-i',str(impact)]
                if info['audio']:
                    graph+=f';[0:a:0]volume={q.volume}[originalaudio];[{idx}:a:0]volume=0.45[impact];[originalaudio][impact]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:level=0:latency=1[aout]'
                else:
                    graph+=f';[{idx}:a:0]volume=0.45,apad=whole_dur={dur},atrim=duration={dur}[aout]'
                audio_args=['-map','[aout]']
            cmd+=['-t',str(dur),'-filter_complex_threads','1','-filter_complex',graph,'-map',output_label,*audio_args,'-c:a','aac','-b:a','160k','-pix_fmt','yuv420p','-movflags','+faststart']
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
                if (m['width'],m['height'])!=(w,h) or abs(m['duration']-dur)>1 or ((info['audio'] or sound) and not m['audio']):raise ValueError('QC output gagal')
                tmp.replace(dest);j['files'].append(dest.name)
                report={**m,'encoder_actual':encoder,'start':q.start,'end':q.end,'elapsed_sec':round(time.monotonic()-started,3),'cache_hit':False}
                j['reports'][dest.name]=report;j['cache_flags'].append(False);j['rendered_count']+=1
                # Cache index failure must never invalidate a successfully verified MP4.
                try:
                    if signature==render_key(p,offset,q.model_dump(),engine,assets):store(index,data/'exports',signature,dest.name,report)
                except (OSError,ValueError):pass
            finally:tmp.unlink(missing_ok=True)
    @app.post('/api/v2/export')
    def export(q:Batch):
        for c in q.clips:
            checked(c)
            if c.hook_style=='balas_komentar' and c.hook.strip() and not c.hook_comment_verified:raise HTTPException(400,'Balas Komentar: konfirmasi bahwa komentar asli sebelum export.')
            if sum(len(row.words) for row in c.word_cues)>12000:raise HTTPException(400,'Terlalu banyak timestamp kata.')
        def work(i,j):
            for n,c in enumerate(q.clips,1):
                g['check_cancel'](i);j['current']=n;encode(i,j,c,n,q.force)
        return job(work,len(q.clips))
