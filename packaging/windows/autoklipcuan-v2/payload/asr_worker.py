"""Offline process executed only in dedicated .venv-asr."""
import json,math,os,sys

def read_pcm_audio(path):
    import wave
    import numpy as np

    with wave.open(str(path), "rb") as w:

        if w.getframerate() != 16000:
            raise ValueError("Expected audio sample rate 16000")

        if w.getnchannels() != 1:
            raise ValueError("Expected mono audio")

        if w.getsampwidth() != 2:
            raise ValueError("Expected 16-bit PCM")

        if w.getcomptype() != "NONE":
            raise ValueError("Expected uncompressed PCM")

        frames = w.getnframes()
        raw = w.readframes(frames)

    if not raw or len(raw) != frames * 2:
        raise ValueError("Audio data invalid")

    pcm = np.frombuffer(raw, dtype="<i2")

    return pcm.astype(np.float32) / 32768.0

def main():
    from faster_whisper import WhisperModel
    audio,model,lang,limit,*flags=sys.argv[1:]
    word_mode=flags==["--words"]
    if flags and not word_mode:raise ValueError("Unknown ASR flags")
    limit=int(limit)
    m=WhisperModel(model,device='cpu',compute_type='int8',local_files_only=True,cpu_threads=min(os.cpu_count() or 4,8),num_workers=1)
    segments,info=m.transcribe(read_pcm_audio(audio),language=None if lang=='auto' else lang,beam_size=3,vad_filter=True,condition_on_previous_text=False,word_timestamps=word_mode)
    out=[]
    for s in segments:
        if not math.isfinite(s.start) or not math.isfinite(s.end):continue
        a=max(0,math.floor(s.start*1000));b=min(limit,math.ceil(s.end*1000))
        t=s.text.strip()
        if a<b and t:
            row=dict(start_ms=a,end_ms=b,text=t)
            if word_mode:
                words=[];last=a
                for w in (s.words or []):
                    if w.start is None or w.end is None or not math.isfinite(w.start) or not math.isfinite(w.end):continue
                    wa=max(last,a,math.floor(w.start*1000));wb=min(b,math.ceil(w.end*1000))
                    wt=w.word.strip()
                    if wa<wb and wt:words.append(dict(start_ms=wa,end_ms=wb,text=wt));last=wb
                row["words"]=words
            out.append(row)
    print(json.dumps(dict(language=info.language,segments=out),ensure_ascii=True))
if __name__=='__main__':main()
