"""V0.5.5 cinematic framing with unchanged experimental speaker selection."""
import argparse, math, subprocess, json
from collections import deque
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

def choose_speaker(scores, target, pending, pending_since, now, last_switch, voiced):
    if not voiced or not scores:
        return target, None, now, last_switch
    best=max(scores,key=scores.get)
    if scores[best]<.012 or best==target or scores[best]<scores.get(target,0)*1.35+.004:
        return target,None,now,last_switch
    if pending!=best: return target,best,now,last_switch
    if now-pending_since>=.45 and now-last_switch>=1.5:
        return best,None,now,now
    return target,pending,pending_since,last_switch

def cinematic_size(w,h,zoom,face):
    base=min(h,int(w*16/9))
    if face:
        # Reserve space around face, including headroom.
        required=max((face[2]-face[0])*1.45*16/9,(face[3]-face[1])*1.65)
        zoom=min(zoom,base/max(1,required))
    zoom=max(1,zoom)
    ch=max(1,min(base,round(base/zoom)))
    return max(1,round(ch*9/16)),ch

def main():
    import cv2
    import numpy as np
    import mediapipe as mp
    from mediapipe.tasks.python import vision, BaseOptions
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('video',type=Path); p.add_argument('--seconds',type=float,default=60)
    p.add_argument('--encoder',choices=['h264_nvenc','libx264'],default='h264_nvenc')
    p.add_argument('--output',type=Path,default=Path('storage/diagnostics/cinematic-crop.mp4'))
    p.add_argument('--style',choices=['natural','cinematic','dramatic'],default='cinematic')
    p.add_argument('--model',type=Path,default=Path(__file__).parent/'models/face_landmarker.task')
    a=p.parse_args()
    if not a.video.is_file() or not a.model.is_file() or not math.isfinite(a.seconds) or a.seconds<=0: p.error('Check video, model and seconds')
    if a.video.resolve()==a.output.resolve(): p.error('Output must differ from source')
    a.output.parent.mkdir(parents=True,exist_ok=True)
    cap=cv2.VideoCapture(str(a.video)); fps=cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or not math.isfinite(fps) or fps<=0: raise RuntimeError('Cannot decode source')
    pcm=subprocess.run(['ffmpeg','-v','error','-i',str(a.video),'-t',str(a.seconds),'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1'],capture_output=True,check=True).stdout
    audio=np.frombuffer(pcm,dtype='<f4')
    if not len(audio): raise RuntimeError('No audio samples')
    rms=np.array([np.sqrt(np.mean(audio[i:i+1600]**2)) for i in range(0,len(audio),1600)])
    threshold=max(.002,min(float(np.percentile(rms,20))*2.5,float(np.percentile(rms,80))*.35))
    history={}; pending=None; pending_since=0.; last_switch=-10.
    opts=vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(a.model)),running_mode=vision.RunningMode.VIDEO,num_faces=5)
    tmp=a.output.with_suffix('.part.mp4'); proc=None; count=0; tracks={}; next_id=1; target=None; center=None; last=-1; records=[]; zoom=1.; shot_start=0.
    try:
        with vision.FaceLandmarker.create_from_options(opts) as detector:
            while count/fps<a.seconds:
                ok,f=cap.read()
                if not ok: break
                h,w=f.shape[:2]; scale=min(1,640/max(h,w)); small=cv2.resize(f,(max(1,int(w*scale)),max(1,int(h*scale))))
                ts=max(last+1,round(count*1000/fps)); last=ts
                r=detector.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(small,cv2.COLOR_BGR2RGB)),ts)
                boxes=[]; mouths={}
                for lm in r.face_landmarks:
                    b=[max(0,min(w-1,int(min(q.x for q in lm)*w))),max(0,min(h-1,int(min(q.y for q in lm)*h))),max(0,min(w,int(max(q.x for q in lm)*w))),max(0,min(h,int(max(q.y for q in lm)*h)))]
                    if b[2]>b[0] and b[3]>b[1]:
                        boxes.append(b)
                        def dist(i,j): return math.hypot((lm[i].x-lm[j].x)*w,(lm[i].y-lm[j].y)*h)
                        mouths[tuple(b)]=dist(13,14)/max(1,dist(61,291))
                tracks,visible,next_id=update_tracks(tracks,boxes,count,next_id,w,h,max(1,round(fps)))
                if target not in tracks: target=max(visible,key=lambda k:(visible[k][2]-visible[k][0])*(visible[k][3]-visible[k][1]),default=None)
                now=count/fps
                voiced=bool(rms[min(len(rms)-1,int(now*10))]>=threshold)
                scores={}
                for k,bx in visible.items():
                    hist=history.setdefault(k,deque())
                    hist.append((now,mouths[tuple(bx)]))
                    while hist and hist[0][0]<now-.65: hist.popleft()
                    vals=np.array([v for _,v in hist])
                    if len(vals)>=max(3,int(fps*.2)):
                        scores[k]=float(np.percentile(vals,90)-np.percentile(vals,10))
                history={k:v for k,v in history.items() if k in tracks}
                previous=target
                target,pending,pending_since,last_switch=choose_speaker(scores,target,pending,pending_since,now,last_switch,voiced)
                if previous!=target: center=None; zoom=1.; shot_start=now

                b=tracks[target][0] if target in tracks else None
                max_zoom={'natural':1.,'cinematic':1.12,'dramatic':1.22}[a.style]
                # Avoid additional upscale when the source is already small.
                max_zoom=min(max_zoom,max(1.,min(h,w*16/9)/1920))
                desired_zoom=max_zoom if b and voiced and now-shot_start>=2.0 else 1.
                zoom+=(1-math.exp(-1/(fps*.9)))*(desired_zoom-zoom)
                cw,ch=cinematic_size(w,h,zoom,b)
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
                records.append({'time_ms':ts,'target':target,'visible_ids':list(visible),'crop':[x,y,cw,ch],'fit':fit,'zoom':round(min(h,w*16/9)/ch,3),'audio_gate':voiced,'mouth_scores':scores})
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
