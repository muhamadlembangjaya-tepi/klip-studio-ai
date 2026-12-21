"""Diagnostic only: face landmarks and mouth opening, not speaker identification."""
import argparse, json, math, subprocess, tempfile
from pathlib import Path
import cv2
import mediapipe as mp
from mediapipe.tasks.python import vision, BaseOptions


def main():
    p=argparse.ArgumentParser()
    p.add_argument('video',type=Path)
    p.add_argument('--model',type=Path,default=Path(__file__).parent/'models'/'face_landmarker.task')
    p.add_argument('--output',type=Path,default=Path('storage/diagnostics'))
    p.add_argument('--seconds',type=float,default=30)
    a=p.parse_args()
    if not a.model.is_file(): p.error('Model file missing: '+str(a.model))
    if not a.video.is_file() or a.seconds<=0: p.error('Invalid input or duration')
    a.output.mkdir(parents=True,exist_ok=True)
    cap=cv2.VideoCapture(str(a.video)); fps=cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or not math.isfinite(fps) or fps<=0: raise RuntimeError('Cannot decode video')
    opts=vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(a.model)),running_mode=vision.RunningMode.VIDEO,num_faces=5)
    records=[]; count=0; last=-1
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td)/'preview.mp4'; writer=None
        try:
            with vision.FaceLandmarker.create_from_options(opts) as detector:
                while count/fps<a.seconds:
                    ok,frame=cap.read()
                    if not ok: break
                    h,w=frame.shape[:2]; scale=min(1,640/max(h,w)); small=cv2.resize(frame,(max(1,int(w*scale)),max(1,int(h*scale))))
                    ts=max(last+1,round(count*1000/fps)); last=ts
                    result=detector.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(small,cv2.COLOR_BGR2RGB)),ts)
                    faces=[]
                    for lm in result.face_landmarks:
                        x1=max(0,min(w-1,int(min(q.x for q in lm)*w))); x2=max(0,min(w-1,int(max(q.x for q in lm)*w)))
                        y1=max(0,min(h-1,int(min(q.y for q in lm)*h))); y2=max(0,min(h-1,int(max(q.y for q in lm)*h)))
                        def dist(i,j): return math.hypot((lm[i].x-lm[j].x)*w,(lm[i].y-lm[j].y)*h)
                        mouth=dist(13,14)/max(1,dist(61,291))
                        faces.append({'box':[x1,y1,x2,y2],'mouth_open_ratio':round(mouth,4)})
                        cv2.rectangle(frame,(x1,y1),(x2,y2),(40,220,80),2)
                        cv2.putText(frame,f'Mouth {mouth:.2f}',(x1,max(20,y1-8)),cv2.FONT_HERSHEY_SIMPLEX,.6,(40,220,80),2)
                    records.append({'time_ms':ts,'faces':faces})
                    if writer is None:
                        writer=cv2.VideoWriter(str(tmp),cv2.VideoWriter_fourcc(*'mp4v'),fps,(w,h))
                        if not writer.isOpened(): raise RuntimeError('Cannot create diagnostic video')
                    writer.write(frame); count+=1
                    if count%max(1,round(fps))==0: print(f'{count/fps:.1f}s | faces: {len(faces)}',flush=True)
        finally:
            cap.release()
            if writer is not None: writer.release()
        if not count: raise RuntimeError('No frames decoded')
        out=a.output/'face-preview.mp4'
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-i',str(tmp),'-an','-c:v','libx264','-pix_fmt','yuv420p','-movflags','+faststart',str(out)],check=True)
    (a.output/'faces.json').write_text(json.dumps({'fps':fps,'frames':records,'note':'Frame-index timestamps; diagnostic only, no speaker identity or audio.'},indent=2),encoding='utf-8')
    print(f'Frames: {count}; frames with faces: {sum(bool(r["faces"]) for r in records)}; output: {out}')

if __name__=='__main__': main()
