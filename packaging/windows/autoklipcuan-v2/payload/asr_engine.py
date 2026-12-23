"""Optional offline ASR orchestration. Never installs or downloads a model at runtime."""
import math,html,json,os,subprocess,sys,tempfile,wave
from pathlib import Path
MAX_RANGE=600
MAX_REMOTE=1800
MAX_AUDIO_BYTES=150*1024*1024
LANGUAGES=('auto','id','en')
def config(root):
    exe=root/'.venv-asr'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    model=root/'asr_models'/'small'
    return exe,model
def installed(root):
    exe,model=config(root)
    return exe.is_file() and all((model/x).is_file() for x in ('model.bin','config.json','tokenizer.json'))
def validate_range(start,end,duration,lang,remote):
    if type(start) not in (int,float) or type(end) not in (int,float) or not all(math.isfinite(x) for x in (start,end,duration)):raise ValueError('Rentang ASR invalid')
    if not 0<=start<end<=duration or not 1<=end-start<=MAX_RANGE:raise ValueError('Rentang ASR 1–600 detik dalam durasi sumber')
    if lang not in LANGUAGES:raise ValueError('Bahasa ASR invalid')
    if remote and duration>MAX_REMOTE:raise ValueError('Smart Link ASR maksimum 30 menit sumber; gunakan video lokal untuk sumber lebih panjang')
    return round(start*1000),round(end*1000)
def timestamp(ms):
    h,r=divmod(ms,3600000);m,r=divmod(r,60000);s,ms=divmod(r,1000)
    return f'{h:02}:{m:02}:{s:02}.{ms:03}'
def make_vtt(result,start_ms,end_ms,media_ms,word_mode=False):
    if not isinstance(result,dict) or set(result)!= {'language','segments'}:raise ValueError('Hasil ASR invalid')
    language=result['language']
    if not isinstance(language,str) or not language or len(language)>12:raise ValueError('Bahasa hasil invalid')
    rows=result['segments']
    if not isinstance(rows,list) or len(rows)>3000:raise ValueError('Jumlah cue ASR invalid')
    out=['WEBVTT',''];count=0;last=-1
    for r in rows:
        if not isinstance(r,dict) or set(r)!= ({'start_ms','end_ms','text','words'} if word_mode else {'start_ms','end_ms','text'}):raise ValueError('Cue ASR invalid')
        a,b,t=r['start_ms'],r['end_ms'],r['text']
        if type(a)is not int or type(b)is not int or not 0<=a<b<=media_ms or a<last:raise ValueError('Timecode ASR invalid')
        if not isinstance(t,str) or not t.strip() or len(t)>2000:raise ValueError('Teks ASR invalid')
        if b+start_ms>end_ms:raise ValueError('Cue di luar rentang sumber')
        text=html.escape(' '.join(t.split()))
        out.extend([str(count+1),timestamp(a+start_ms)+' --> '+timestamp(b+start_ms),text,''])
        count+=1;last=a
    if not count:raise ValueError('Tidak ada dialog terdeteksi dalam rentang terpilih')
    return '\n'.join(out),count,language
def run(cmd,timeout,env=None):
    try:r=subprocess.run(cmd,check=True,capture_output=True,timeout=timeout,env=env)
    except subprocess.TimeoutExpired:raise ValueError('Proses ASR atau audio melebihi waktu maksimum')
    except (subprocess.CalledProcessError,OSError):raise ValueError('Proses audio/ASR gagal; periksa FFmpeg, model, dan audio sumber')
    return r.stdout
def make_word_cues(result,start_ms,media_ms):
    # Word timestamps are measured by Whisper. Invalid/mismatched cues are left for explicit fallback.
    out=[];total=0
    for row in result['segments']:
        a,b=row['start_ms'],row['end_ms'];text=' '.join(row['text'].split())
        words=[];last=a
        raw=row.get('words',[])
        if not isinstance(raw,list) or len(raw)>2000:continue
        for w in raw:
            if not isinstance(w,dict) or set(w)!={'start_ms','end_ms','text'}:break
            wa,wb,wt=w['start_ms'],w['end_ms'],w['text']
            if type(wa)is not int or type(wb)is not int or not a<=last<=wa<wb<=b<=media_ms or not isinstance(wt,str) or not wt.strip() or len(wt.split())!=1:break
            words.append(dict(start_ms=wa+start_ms,end_ms=wb+start_ms,text=wt.strip()));last=wb
        if len(words)!=len(raw) or not words or ' '.join(w['text'] for w in words)!=text:continue
        total+=len(words)
        if total>12000:break
        out.append(dict(start_ms=a+start_ms,end_ms=b+start_ms,text=text,words=words))
    return out
def transcribe(root,path,duration,start,end,language,remote=False,word_timestamps=False):
    a,b=validate_range(start,end,duration,language,remote)
    root=Path(root);exe,model=config(root)
    if not installed(root):raise ValueError('Mesin/model ASR belum tersedia. Jalankan installer ASR opsional.')
    with tempfile.TemporaryDirectory(prefix='klip-asr-') as folder:
        folder=Path(folder)
        if remote:
            # URL must be canonicalized by app before dispatch. Audio only, bounded source length.
            run([sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist','--no-progress','--no-part','--max-filesize',str(MAX_AUDIO_BYTES),'-f','ba','-o',str(folder/'audio.%(ext)s'),'--',path],300)
            files=[x for x in folder.glob('audio.*') if x.is_file()]
            if len(files)!=1 or files[0].stat().st_size>MAX_AUDIO_BYTES:raise ValueError('Audio Smart Link tidak tersedia atau terlalu besar')
            path=str(files[0])
        wav=folder/'speech.wav'
        run(['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y','-i',path,'-ss',str(a/1000),'-t',str((b-a)/1000),'-map','0:a:0','-vn','-ac','1','-ar','16000','-c:a','pcm_s16le',str(wav)],180)
        with wave.open(str(wav),'rb') as w:
            media_ms=math.floor(w.getnframes()*1000/w.getframerate())
        if media_ms<1000 or abs(media_ms-(b-a))>1000:raise ValueError('Durasi audio tidak cocok dengan rentang')
        # Millisecond truncation at end of requested media; not beyond supplied evidence.
        limit=min(media_ms,b-a)
        env={**os.environ,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','PYTHONDONTWRITEBYTECODE':'1'}
        raw=run([str(exe),str(root/'asr_worker.py'),str(wav),str(model),language,str(limit)]+(['--words'] if word_timestamps else []),900,env)
        if len(raw)>2_000_000:raise ValueError('Hasil ASR terlalu besar')
        try:result=json.loads(raw)
        except (ValueError,UnicodeError):raise ValueError('Respons mesin ASR invalid')
        vtt,count,detected=make_vtt(result,a,b,limit,word_timestamps)
        response=dict(transcript=vtt,segment_count=count,language=detected,start_ms=a,end_ms=b,remote_audio_only=remote,mode='transcript_only')
        if word_timestamps:response['word_cues']=make_word_cues(result,a,limit)
        return response
