"""Integrated transcript-only Smart Clip pipeline. No rendering or cloud AI."""
import json
import math
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import URLError
import asr_engine as asr
import clip_analysis as ca
import long_asr as lasr
import long_analysis as la
import smart_youtube as sy
import fast_recommend as fast

MODELS=('qwen2.5:3b','qwen2.5:7b','qwen3:4b','gemma3:4b')
MODES=('auto','manual','asr')

def validate(q,duration):
    start,end=q.start,q.end
    if not all(type(x) in (float,int) and math.isfinite(x) for x in (start,end,duration)):
        raise ValueError('Rentang video tidak valid')
    if not 0<=start<end<=duration or not 1<=end-start<=lasr.MAX_LOCAL:
        raise ValueError('Rentang analisis 1–7200 detik di dalam durasi sumber')
    a,b=round(start*1000),min(round(end*1000),math.floor(duration*1000))
    if b-a<1000:raise ValueError('Rentang analisis terlalu pendek')
    if q.input_mode not in MODES or getattr(q,'recommendation_mode','ai') not in ('quick','ai') or (getattr(q,'recommendation_mode','ai')=='ai' and q.model not in MODELS):raise ValueError('Mode atau model lokal tidak didukung')
    if q.caption_language not in ('id','en') or q.language not in asr.LANGUAGES:raise ValueError('Bahasa tidak didukung')
    if q.preset not in ca.PRESETS or not 5<=q.minimum<=q.maximum<=180 or not 1<=q.count<=10:
        raise ValueError('Preset, durasi klip atau jumlah klip tidak valid')
    if q.input_mode=='manual' and not q.transcript.strip():raise ValueError('Tempel atau impor transkrip terlebih dahulu')
    if q.input_mode!='manual' and q.transcript:raise ValueError('Transkrip manual harus memakai mode manual')
    return a,b

def probe_model(model):
    """Only query the local runtime; never request pulls or send source data."""
    opener=build_opener(ProxyHandler({}),ca.NoRedirect())
    try:
        with opener.open(Request('http://127.0.0.1:11434/api/tags'),timeout=5) as response:
            raw=response.read(256001)
        if len(raw)>256000:raise ValueError('Daftar model terlalu besar')
        data=json.loads(raw)
        if not isinstance(data.get('models'),list):raise ValueError('Daftar model tidak valid')
        if not any(isinstance(row,dict) and model in (row.get('name'),row.get('model')) for row in data['models']):
            raise ValueError('Model lokal belum terpasang: '+model)
    except (OSError,URLError,TimeoutError,AttributeError,TypeError) as exc:
        raise ValueError('Ollama lokal belum siap. Jalankan Ollama sebelum analisis.') from exc

def scoped_vtt(raw,duration,a,b):
    rows=ca.parse_subtitles(raw,math.floor(duration*1000))
    # Preserve real cue boundaries; do not invent partial sentence timestamps.
    rows=[r for r in rows if a<=r['start_ms']<r['end_ms']<=b]
    if not rows:raise ValueError('Tidak ada cue subtitle lengkap dalam rentang terpilih')
    return lasr.render_vtt(rows),len(rows)

def run_pipeline(root,path,duration,q,remote,a,b,fetch_captions,cancelled,notify):
    """Return validated recommendations and recoverable transcript separately."""
    if cancelled():return None
    method=getattr(q,'recommendation_mode','ai')
    if method=='ai':
        notify(phase='checking_model')
        probe_model(q.model)
    if cancelled():return None
    raw=None;origin=None
    if q.input_mode=='manual':
        raw,_=scoped_vtt(q.transcript,duration,a,b)
        origin='manual'
    elif q.input_mode=='auto' and remote:
        notify(phase='captions')
        try:
            raw,_=scoped_vtt(fetch_captions(),duration,a,b)
            origin='youtube_captions'
        except ValueError:
            notify(caption_fallback=True)
    if cancelled():return None
    if raw is None:
        if remote and not q.allow_remote_audio:
            raise ValueError('Subtitle tidak tersedia. Izinkan unduhan audio untuk proses lokal atau impor subtitle.')
        if not asr.installed(root):
            raise ValueError('Mesin/model ASR belum tersedia. Impor subtitle atau pasang mesin ASR opsional.')
        ranges=lasr.plan_ranges(a/1000,b/1000,duration,q.language,False)
        notify(phase='transcribing',current=0,processed=0,total=len(ranges))
        def asr_notify(**fields):notify(**fields)
        if remote and sy.should_section(duration,ranges):
            result=sy.transcribe_sections(root,path,duration,ranges,q.language,cancelled,asr_notify,prefer_direct=True)
        else:
            result=lasr.transcribe_long(root,path,duration,ranges,q.language,remote,cancelled,asr_notify)
        if result is None or cancelled():return None
        raw,_=scoped_vtt(result['transcript'],duration,a,b);origin='local_asr'
    # Persist only a fully acquired, validated transcript for retries if AI fails.
    rows=ca.parse_subtitles(raw,math.floor(duration*1000))
    coverage=sum(y-x for x,y in ca.coverage(rows))
    notify(phase='planning',transcript=raw,transcript_origin=origin,segment_count=len(rows),
           evidence_ms=coverage,range_ms=b-a)
    if cancelled():return None
    if method=='quick':
        notify(phase='analyzing',current=1,processed=0,total=1,validated=0)
        result=fast.recommend(rows,math.floor(duration*1000),a,b,q.minimum,q.maximum,q.count,q.preset,q.goal,cancelled)
        if result is None or cancelled():return None
        notify(processed=1,validated=1)
        return dict(result=result,completed=1,total=1,coverage_ms=coverage,supplied_ms=coverage,
                    partial=False,cancelled=False,errors=[],transcript_origin=origin,segment_count=len(rows),
                    range_start_ms=a,range_end_ms=b,render_started=False,recommendation_mode='quick')
    plan=la.prepare_chunks(raw,math.floor(duration*1000),q.preset,q.goal,q.minimum,q.maximum,q.count)
    completed=[];errors=[]
    notify(phase='analyzing',current=0,processed=0,total=len(plan['chunks']),validated=0)
    for i,chunk in enumerate(plan['chunks']):
        if cancelled():return None
        notify(current=i+1)
        try:
            focused=dict(chunk,request=chunk['request']+'\nSmart Clip: fokus kandidat klip terbaik. Timeline dan highlights boleh kosong (gunakan []); strategi singkat. Jangan mengarang timecode atau kutipan bukti.')
            answer=ca.ollama(focused,q.model)
            ca.validate(answer,chunk)
            completed.append((i,answer))
        except Exception as exc:
            errors.append(dict(batch=i+1,reason=str(exc)[:250] if isinstance(exc,ValueError) else 'Mesin AI gagal'))
            notify(processed=i+1,validated=len(completed),failed_batches=len(errors))
            if i==0 and isinstance(exc,ValueError) and ('Ollama lokal' in str(exc) or 'Model tidak' in str(exc)):break
            continue
        notify(processed=i+1,validated=len(completed),failed_batches=len(errors))
    if cancelled():return None
    if not completed:raise ValueError('Tidak ada batch AI yang tervalidasi. Transkrip tersedia untuk dicoba ulang.')
    output=la.merge(plan,completed,False,errors)
    return dict(**output,transcript_origin=origin,segment_count=len(rows),
                range_start_ms=a,range_end_ms=b,render_started=False,recommendation_mode='ai')
