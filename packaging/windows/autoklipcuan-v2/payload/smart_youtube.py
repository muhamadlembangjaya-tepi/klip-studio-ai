"""Bounded audio-only sections for Smart Clip; never downloads full video here."""
import math
import queue
import re
import subprocess
import threading
import time
import shutil
import sys
import tempfile
from pathlib import Path
import asr_engine as asr
import long_asr as lasr
import clip_analysis as ca

# Up to 3 existing five-minute ASR parts per remote retrieval.
BLOCK_PARTS=3

def yt_args():
    args=[sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist',
          '--socket-timeout','15','--retries','1','--fragment-retries','1']
    if shutil.which('deno'):args.extend(['--js-runtimes','deno'])
    return args

def fetch_captions(url,duration,preferred):
    """One request for the preferred caption language; fallback language in same request."""
    if preferred not in ('id','en'):raise ValueError('Bahasa subtitle tidak didukung')
    alternate='en' if preferred=='id' else 'id'
    with tempfile.TemporaryDirectory(prefix='klip-smart-caption-') as folder:
        folder=Path(folder)
        try:
            asr.run(yt_args()+['--skip-download','--write-subs','--write-auto-subs',
                   '--sub-langs',preferred+','+alternate,'--sub-format','vtt',
                   '-o',str(folder/'caption.%(ext)s'),'--',url],55)
        except ValueError as exc:
            raise ValueError('Subtitle YouTube tidak tersedia') from exc
        for language in (preferred,alternate):
            p=folder/f'caption.{language}.vtt'
            if not p.is_file() or p.stat().st_size>ca.MAX_SUB:continue
            try:
                raw=p.read_text(encoding='utf-8-sig')
                ca.parse_subtitles(raw,math.floor(duration*1000))
                return raw
            except (ValueError,UnicodeError,OSError):continue
    raise ValueError('Subtitle YouTube tidak tersedia')

def download_section(url,folder,a,b):
    """Use the same yt-dlp section mechanism as the existing video renderer."""
    span=(b-a)/1000
    if not 1<=span<=900:raise ValueError('Rentang audio sementara tidak valid')
    asr.run(yt_args()+['--no-progress','--no-part',
             '--max-filesize',str(asr.MAX_AUDIO_BYTES),
             '--download-sections',f'*{a/1000:.3f}-{b/1000:.3f}',
             '-f','ba','-o',str(folder/'audio.%(ext)s'),'--',url],180)
    files=[x for x in folder.glob('audio.*') if x.is_file()]
    if len(files)!=1 or not 0<files[0].stat().st_size<=asr.MAX_AUDIO_BYTES:
        raise ValueError('Audio rentang YouTube tidak tersedia atau terlalu besar')
    p=files[0]
    try:
        actual=float(asr.run(['ffprobe','-v','error','-show_entries','format=duration',
                     '-of','default=noprint_wrappers=1:nokey=1',str(p)],30).decode().strip())
    except (ValueError,UnicodeError) as exc:raise ValueError('Durasi potongan audio tidak bisa diperiksa') from exc
    if not math.isfinite(actual) or actual<=0 or abs(actual-span)>1:
        raise ValueError('Durasi potongan audio tidak cocok; coba ulang atau Full Download')
    return p

def run_download(cmd,folder,cancelled,notify,timeout=300,idle=45):
    """Stream progress and stop the native downloader on cancel or stalled transfer."""
    proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace')
    lines=queue.SimpleQueue()
    def read():
        try:
            for line in proc.stdout:lines.put(line)
        except (OSError,ValueError):pass
        finally:lines.put(None)
    reader=threading.Thread(target=read,daemon=True);reader.start()
    start=last=time.monotonic();finished=False
    try:
        while not finished:
            if cancelled():return False
            now=time.monotonic()
            if now-start>timeout or now-last>idle:
                raise ValueError('Unduhan audio terlalu lama. Coba ulang atau gunakan video dari komputer.')
            if any(p.is_file() and p.stat().st_size>asr.MAX_AUDIO_BYTES for p in folder.glob('audio.*')):
                raise ValueError('Audio melebihi batas 150 MB')
            try:line=lines.get(timeout=.25)
            except queue.Empty:continue
            if line is None:finished=True;continue
            last=time.monotonic()
            m=re.search(r'\[download\]\s+(\d+(?:\.\d+)?)%',line)
            if m:notify(download_percent=min(100,float(m.group(1))))
        if cancelled():return False
        if proc.wait(timeout=10)!=0:raise ValueError('Audio YouTube tidak dapat diunduh. Coba ulang atau gunakan video dari komputer.')
        notify(download_percent=100)
        return True
    except subprocess.TimeoutExpired as exc:
        raise ValueError('Unduhan audio tidak selesai tepat waktu') from exc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:proc.wait(timeout=3)
            except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
        if proc.stdout:proc.stdout.close()
        reader.join(timeout=1)

def transcribe_direct(root,url,duration,ranges,language,cancelled,notify):
    """One native low-bitrate audio-only download; transcribe only selected range."""
    if not 0<duration<=lasr.MAX_LOCAL:raise ValueError('Durasi sumber audio melebihi batas')
    if cancelled():return None
    with tempfile.TemporaryDirectory(prefix='klip-smart-direct-') as folder:
        folder=Path(folder)
        notify(phase='downloading',current=0,download_percent=0)
        cmd=yt_args()+['--newline','--progress','--no-part','--max-filesize',
          str(asr.MAX_AUDIO_BYTES),'-f','ba[abr<=96]/ba[abr<=128]/wa',
          '-o',str(folder/'audio.%(ext)s'),'--',url]
        if not run_download(cmd,folder,cancelled,notify) or cancelled():return None
        files=[p for p in folder.glob('audio.*') if p.is_file()]
        if len(files)!=1 or not 0<files[0].stat().st_size<=asr.MAX_AUDIO_BYTES:
            raise ValueError('Audio YouTube tidak tersedia atau terlalu besar')
        try:
            actual=float(asr.run(['ffprobe','-v','error','-show_entries','format=duration',
                      '-of','default=noprint_wrappers=1:nokey=1',str(files[0])],30).decode().strip())
        except (ValueError,UnicodeError) as exc:raise ValueError('Durasi audio tidak bisa diperiksa') from exc
        if not math.isfinite(actual) or actual<=0 or abs(actual-duration)>2:
            raise ValueError('Durasi audio tidak cocok dengan video')
        if cancelled():return None
        notify(phase='transcribing',current=0)
        result=lasr.transcribe_long(root,str(files[0]),duration,ranges,language,False,cancelled,notify)
        if result:result=dict(result,remote_audio_only=True)
        return result

def should_section(duration,ranges):
    a,b=ranges[0][0],ranges[-1][1]
    # Whole audio is efficient for most of a source <=30 min. For small selections
    # or any longer source, only retrieve the requested blocks.
    return duration>asr.MAX_REMOTE or (b-a)/1000<duration/2

def transcribe_sections(root,url,duration,ranges,language,cancelled,notify,prefer_direct=False):
    """Transcribe local zero-based block slices and restore absolute source times."""
    if prefer_direct and duration<=lasr.MAX_LOCAL:
        return transcribe_direct(root,url,duration,ranges,language,cancelled,notify)
    cues=[];languages=set();silent=0;processed=0
    if not ranges or any(not 0<=a<b<=math.floor(duration*1000) for a,b in ranges):
        raise ValueError('Rentang audio tidak valid')
    for i in range(0,len(ranges),BLOCK_PARTS):
        if cancelled():return None
        block=ranges[i:i+BLOCK_PARTS]
        base,end=block[0][0],block[-1][1]
        span=(end-base)/1000
        with tempfile.TemporaryDirectory(prefix='klip-smart-audio-') as folder:
            notify(phase='downloading',current=i+1)
            path=download_section(url,Path(folder),base,end)
            if cancelled():return None
            for a,b in block:
                if cancelled():return None
                notify(phase='transcribing',current=processed+1)
                ra,rb=a-base,b-base
                try:
                    result=asr.transcribe(root,str(path),span,ra/1000,rb/1000,language,False)
                except ValueError as exc:
                    if str(exc)!=lasr.SILENCE:raise
                    silent+=1
                else:
                    rows=lasr.validated_cues(result,ra,rb)
                    for r in rows:
                        cue=dict(r,start_ms=r['start_ms']+base,end_ms=r['end_ms']+base)
                        if not a<=cue['start_ms']<cue['end_ms']<=b:
                            raise ValueError('Timecode audio di luar rentang sumber')
                        cues.append(cue)
                    languages.add(result['language'])
                    lasr.render_vtt(cues)
                processed+=1
                notify(processed=processed,segment_count=len(cues),silent_chunks=silent,
                       processed_seconds=(b-ranges[0][0])/1000)
    if cancelled():return None
    if not cues:raise ValueError(lasr.SILENCE)
    transcript=lasr.render_vtt(cues)
    if len(ca.parse_subtitles(transcript,ranges[-1][1]))!=len(cues):
        raise ValueError('Validasi akhir transkrip gagal')
    return dict(transcript=transcript,segment_count=len(cues),languages=sorted(languages),
                start_ms=ranges[0][0],end_ms=ranges[-1][1],silent_chunks=silent,
                remote_audio_only=True,mode='transcript_only',render_started=False)
