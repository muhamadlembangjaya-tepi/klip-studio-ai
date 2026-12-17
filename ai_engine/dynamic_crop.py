"""V0.5.2: spatial face tracking, not active speaker detection."""
import argparse, math, subprocess, json
from pathlib import Path

def update_tracks(tracks, boxes, frame, next_id, width, height, ttl):
    pairs=[]
    for k,(old,last) in tracks.items():
        for j,b in enumerate(boxes):
            d=math.hypot((old[0]+old[2]-b[0]-b[2])/2,(old[1]+old[3]-b[1]-b[3])/2)
            if d<.18*math.hypot(width,height): pairs.append((d,k,j))
    used=set(); assigned=set(); visible={}
    for _,k,j in sorted(pairs):
        if k in used or j in assigned: continue
        used.add(k); assigned.add(j); visible[k]=boxes[j]
    for j,b in enumerate(boxes):
        if j not in assigned: visible[next_id]=b; next_id+=1
    tracks={k:v for k,v in tracks.items() if frame-v[1]<=ttl}
    tracks.update({k:(b,frame) for k,b in visible.items()})
    return tracks,visible,next_id

def main():
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import vision, BaseOptions
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('video',type=Path); p.add_argument('--seconds',type=float,default=60)
    p.add_argument('--encoder',choices=['h264_nvenc','libx264'],default='h264_nvenc')
    p.add_argument('--output',type=Path,default=Path('storage/diagnostics/dynamic-crop.mp4'))
    p.add_argument('--model',type=Path,default=Path(__file__).parent/'models/face_landmarker.task')
    a=p.parse_args()
    if not a.video.is_file() or not a.model.is_file() or not math.isfinite(a.seconds) or a.seconds<=0: p.error('Check video, model and seconds')
    if a.video.resolve()==a.output.resolve(): p.error('Output must differ from source')
    a.output.parent.mkdir(parents=True,exist_ok=True)
    cap=cv2.VideoCapture(str(a.video)); fps=cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or not math.isfinite(fps) or fps<=0: raise RuntimeError('Cannot decode source')
    opts=vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(a.model)),running_mode=vision.RunningMode.VIDEO,num_faces=5)
    tmp=a.output.with_suffix('.part.mp4'); proc=None; count=0; tracks={}; next_id=1; target=None; center=None; last=-1; records=[]
    try:
        with vision.FaceLandmarker.create_from_options(opts) as detector:
            while count/fps<a.seconds:
                ok,f=cap.read()
                if not ok: break
                h,w=f.shape[:2]; scale=min(1,640/max(h,w)); small=cv2.resize(f,(max(1,int(w*scale)),max(1,int(h*scale))))
                ts=max(last+1,round(count*1000/fps)); last=ts
                r=detector.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(small,cv2.COLOR_BGR2RGB)),ts)
                boxes=[]
                for lm in r.face_landmarks:
                    b=[max(0,min(w-1,int(min(q.x for q in lm)*w))),max(0,min(h-1,int(min(q.y for q in lm)*h))),max(0,min(w,int(max(q.x for q in lm)*w))),max(0,min(h,int(max(q.y for q in lm)*h)))]
                    if b[2]>b[0] and b[3]>b[1]: boxes.append(b)
                tracks,visible,next_id=update_tracks(tracks,boxes,count,next_id,w,h,max(1,round(fps)))
                if target not in tracks: target=max(visible,key=lambda k:(visible[k][2]-visible[k][0])*(visible[k][3]-visible[k][1]),default=None)
                # Largest initial face, then hold identity; no mouth-based speaker claims.
                ch=min(h,int(w*16/9)); cw=max(1,int(ch*9/16)); ch=max(1,ch)
                b=tracks[target][0] if target in tracks else None
                desired=( (b[0]+b[2])/2, (b[1]+b[3])/2+ch*.12 ) if b else (w/2,h/2)
                alpha=1-math.exp(-1/(fps*.22)); center=desired if center is None else tuple(x+alpha*(y-x) for x,y in zip(center,desired))
                x=max(0,min(w-cw,round(center[0]-cw/2))); y=max(0,min(h-ch,round(center[1]-ch/2)))
                # If face cannot fit safely, preserve whole image with letterboxing.
                fit=bool(b and (b[2]-b[0]>cw*.85 or b[3]-b[1]>ch*.85))
                if b and not fit:
                    x=max(0,min(w-cw,min(b[0],max(b[2]-cw,x)))); y=max(0,min(h-ch,min(b[1],max(b[3]-ch,y))))
                if fit:
                    import numpy as np
                    s=min(1080/w,1920/h); resized=cv2.resize(f,(max(1,round(w*s)),max(1,round(h*s))),interpolation=cv2.INTER_LANCZOS4); out=np.zeros((1920,1080,3),dtype=np.uint8); rh,rw=resized.shape[:2]; out[(1920-rh)//2:(1920-rh)//2+rh,(1080-rw)//2:(1080-rw)//2+rw]=resized
                else: out=cv2.resize(f[y:y+ch,x:x+cw],(1080,1920),interpolation=cv2.INTER_LANCZOS4)
                if proc is None:
                    cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s','1080x1920','-r',str(fps),'-i','pipe:0','-i',str(a.video),'-map','0:v:0','-map','1:a:0?','-c:v',a.encoder,*(['-preset','p6','-rc','vbr','-cq','18','-b:v','0'] if a.encoder=='h264_nvenc' else ['-preset','medium','-crf','17']),'-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-shortest','-movflags','+faststart',str(tmp)]
                    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
                proc.stdin.write(out.tobytes()); count+=1
                records.append({'time_ms':ts,'target':target,'visible_ids':list(visible),'crop':[x,y,cw,ch],'fit':fit})
                if count%max(1,round(fps))==0: print(f'{count/fps:.1f}s | face ID {target} | visible {len(visible)}',flush=True)
        if not proc: raise RuntimeError('No frames')
        proc.stdin.close()
        if proc.wait()!=0: raise RuntimeError('FFmpeg failed; retry --encoder libx264')
        tmp.replace(a.output)
        a.output.with_suffix('.json').write_text(json.dumps(records),encoding='utf-8')
        print('DONE:',a.output)
    finally:
        cap.release()
        if proc and proc.poll() is None:
            proc.kill(); proc.wait()
        if tmp.exists(): tmp.unlink()
if __name__=='__main__': main()
