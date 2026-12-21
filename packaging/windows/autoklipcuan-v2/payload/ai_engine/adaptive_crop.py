import argparse, math, subprocess, json, tempfile
from pathlib import Path

class PortraitLock:
    """Fixed-scale framing. Hold short gaps and return gently to centre."""
    def __init__(self,policy,focus=None):
        self.focus=focus; self.anchor=None
        try:
            from .face_crop import FaceCropSelector,contain_axis
            from .smart_tracking import SmartFaceTracker
        except ImportError:
            from face_crop import FaceCropSelector,contain_axis
            from smart_tracking import SmartFaceTracker
        self.track=SmartFaceTracker()
        self.select=FaceCropSelector(policy)
        self.bound=contain_axis
        self.point=None
        self.seen=None
        self.time=None

    def step(self,boxes,now,w,h):
        visible=self.track.update(boxes,now,w,h)
        # A manual crop stays fixed. A picked track is anchored at its first visible frame.
        if self.focus and self.focus['mode']=='fixed':
            vw=min(w,h*9/16);vh=vw*16/9
            return None,visible,max(0.,min(w-vw,self.focus['x']*w-vw/2)),max(0.,min(h-vh,self.focus['y']*h-vh/2)),vw,vh
        pinned=self.focus and now+.001>=self.focus['at']
        if pinned:
            if self.anchor is None:
                self.anchor=(self.focus['x']*w,self.focus['y']*h)
                self.point=self.anchor
                self.select.target=None
            if self.select.target not in self.track.tracks:
                def distance(k):
                    l,t,r,b=visible[k]
                    return math.hypot(((l+r)/2-self.anchor[0])/w,((t+b)/2-self.anchor[1])/h)
                key=min(visible,key=distance,default=None)
                self.select.target=key if key is not None and distance(key)<.135 else None
            target=self.select.target if self.select.target in visible else None
            if target is not None:
                l,t,r,b=visible[target]
                self.anchor=((l+r)/2,(t+b)/2)
        else:
            target=self.select.update(visible,self.track.tracks,now,w,h)
            if self.seen is None and target is None and visible:
                target=self.select.choose(visible,w,h)
                self.select.target=target
        box=visible.get(target)
        vh=min(h,w*16/9)
        vw=vh*9/16
        dt=0 if self.time is None else max(0,now-self.time)
        self.time=now
        if box:
            goal=((box[0]+box[2])/2,(box[1]+box[3])/2+vh*.12)
            if self.seen is None:self.point=goal
            self.seen=now
        elif pinned or (self.seen is not None and now-self.seen<.75):
            goal=self.point
        else:goal=(w/2,h/2)
        alpha=1-math.exp(-dt/(.19 if box else .6))
        cx,cy=self.point or goal
        if abs(goal[0]-cx)>vw*.035:cx+=alpha*(goal[0]-cx)
        if abs(goal[1]-cy)>vh*.035:cy+=alpha*(goal[1]-cy)
        if box:
            # Keep room for hair and shoulders whenever the source permits.
            mx=min((box[2]-box[0])*.32,max(0.,(vw-(box[2]-box[0]))/2))
            my=min((box[3]-box[1])*.28,max(0.,(vh-(box[3]-box[1]))/2))
            cx=self.bound(cx,vw,box[0]-mx,box[2]+mx,w)
            cy=self.bound(cy,vh,box[1]-my,box[3]+my,h)
        x=max(0.,min(w-vw,cx-vw/2))
        y=max(0.,min(h-vh,cy-vh/2))
        self.point=(x+vw/2,y+vh/2)
        return target,visible,x,y,vw,vh

def report_ffmpeg_failure(proc, stderr_file, encoder):
    # File-backed stderr avoids a full PIPE blocking raw frame writes.
    # Only emit structured evidence after FFmpeg has actually exited nonzero.
    code=proc.poll()
    if code is None or code==0 or stderr_file is None: return
    stderr_file.flush(); stderr_file.seek(0,2); size=stderr_file.tell()
    limit=65536; stderr_file.seek(max(0,size-limit))
    detail=stderr_file.read(limit).decode('utf-8',errors='replace')
    print('KLIP_ENCODER_FAILURE:'+json.dumps(dict(encoder=encoder,exit_code=code,stderr=detail,truncated=size>limit),ensure_ascii=True),flush=True)


def main():
    import cv2
    import numpy as np
    import mediapipe as mp
    from mediapipe.tasks.python import vision, BaseOptions
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('video',type=Path); p.add_argument('--seconds',type=float,default=60)
    p.add_argument('--encoder',choices=['h264_nvenc','h264_qsv','libx264'],default='h264_nvenc')
    p.add_argument('--performance-mode',choices=['fast','balanced','quality'],default='quality')
    p.add_argument('--output',type=Path,default=Path('storage/diagnostics/adaptive-crop.mp4'))
    p.add_argument('--camera-mode',choices=['face_crop'],default='face_crop')
    p.add_argument('--face-target',choices=['largest','center','left','right'],default='largest')
    p.add_argument('--tracking-mode', choices=['legacy','smart'], default='legacy')
    p.add_argument('--style',choices=['natural','cinematic','dramatic'],default='cinematic')
    p.add_argument('--model',type=Path,default=Path(__file__).parent/'models/face_landmarker.task')
    p.add_argument('--logo-json',default=None)
    p.add_argument('--text-filter',default='')
    p.add_argument('--text-cwd',default=None)
    p.add_argument('--focus-json')
    p.add_argument('--draft',action='store_true')
    a=p.parse_args()
    ow,oh=(540,960) if a.draft else (1080,1920)
    framer=PortraitLock(a.face_target,json.loads(a.focus_json) if a.focus_json else None)
    logo=None
    if a.logo_json:
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
        from overlay_composer import Logo, compose
        logo=Logo(**json.loads(a.logo_json))
    preset = {
        'h264_nvenc': {'fast':'p4','balanced':'p5','quality':'p6'},
        'h264_qsv': {'fast':'veryfast','balanced':'medium','quality':'veryslow'},
        'libx264': {'fast':'veryfast','balanced':'fast','quality':'medium'}
    }[a.encoder][a.performance_mode]
    encoder_options = {
        'h264_nvenc': ['-preset',preset,'-rc','vbr','-cq','18','-b:v','0'],
        'h264_qsv': ['-preset',preset,'-global_quality','18'],
        'libx264': ['-preset',preset,'-crf','17']
    }[a.encoder]
    pixel_format = 'nv12' if a.encoder=='h264_qsv' else 'yuv420p'
    if not a.video.is_file() or not a.model.is_file() or not math.isfinite(a.seconds) or a.seconds<=0: p.error('Check video, model and seconds')
    if a.video.resolve()==a.output.resolve(): p.error('Output must differ from source')
    a.output.parent.mkdir(parents=True,exist_ok=True)
    cap=cv2.VideoCapture(str(a.video)); fps=cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or not math.isfinite(fps) or fps<=0: raise RuntimeError('Cannot decode source')
    opts=vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(a.model)),running_mode=vision.RunningMode.VIDEO,num_faces=8)
    tmp=a.output.with_suffix('.part.mp4'); proc=None; stderr_file=None; count=0; last=-1; records=[]
    try:
        with vision.FaceLandmarker.create_from_options(opts) as detector:
            while count/fps<a.seconds:
                ok,f=cap.read()
                if not ok: break
                h,w=f.shape[:2]; scale=min(1,960/max(h,w)); small=cv2.resize(f,(max(1,int(w*scale)),max(1,int(h*scale))))
                ts=max(last+1,round(count*1000/fps)); last=ts
                r=detector.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(small,cv2.COLOR_BGR2RGB)),ts)
                boxes=[]
                for lm in r.face_landmarks:
                    b=[max(0,min(w-1,int(min(q.x for q in lm)*w))),max(0,min(h-1,int(min(q.y for q in lm)*h))),max(0,min(w,int(max(q.x for q in lm)*w))),max(0,min(h,int(max(q.y for q in lm)*h)))]
                    if b[2]>b[0] and b[3]>b[1]:
                        boxes.append(b)
                now=count/fps
                target,visible,x,y,cw,ch=framer.step(boxes,now,w,h)
                scale=ow/cw
                mat=np.array([[scale,0,-x*scale],[0,scale,-y*scale]],dtype=np.float32)
                out=cv2.warpAffine(f,mat,(ow,oh),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
                if proc is None:
                    cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f'{ow}x{oh}','-r',str(fps),'-i','pipe:0','-i',str(a.video),'-map','0:v:0','-map','1:a:0?','-c:v',a.encoder,*encoder_options,'-pix_fmt',pixel_format,'-c:a','aac','-b:a','192k','-shortest','-movflags','+faststart',str(tmp)]
                    if logo is not None:cmd=compose(cmd,logo,width=ow,height=oh,audio_input=1)
                    if a.text_filter:
                        import sys
                        sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
                        from text_composer import append_text
                        cmd=append_text(cmd,a.text_filter)
                    print(f'ENCODER {a.encoder} | MODE {a.performance_mode} | PRESET {preset}',flush=True)
                    stderr_file=tempfile.TemporaryFile(mode="w+b",dir=a.output.parent)
                    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stderr=stderr_file,cwd=a.text_cwd)
                try: proc.stdin.write(out.tobytes())
                except BrokenPipeError as exc:
                    try: code=proc.wait(timeout=5)
                    except subprocess.TimeoutExpired: code=proc.poll()
                    report_ffmpeg_failure(proc,stderr_file,a.encoder)
                    raise RuntimeError(f'RENDER_ERROR: FFmpeg menutup pipe pada {count/fps:.2f}s (exit {code}, encoder {a.encoder}, preset {preset}). Periksa audio sumber dan stderr FFmpeg') from exc
                count+=1
                records.append(dict(time_ms=ts,view=[x/w,y/h,cw/w,ch/h],faces=[[k,b[0]/w,b[1]/h,(b[2]-b[0])/w,(b[3]-b[1])/h] for k,b in visible.items()],target=target,visible_ids=list(visible),crop=[x,y,cw,ch],fit=False,zoom=1.,wide_fraction=0.,tracking_mode='smart',camera_mode='face_crop',face_target=a.face_target))
                if count%max(1,round(fps))==0: print(f'{count/fps:.1f}s | face ID {target} | visible {len(visible)}',flush=True)
        if not proc: raise RuntimeError('No frames')
        if count/fps < a.seconds-1.0:
            raise RuntimeError(f'RENDER_ERROR: Video sumber tidak lengkap ({count/fps:.2f}s / {a.seconds:.2f}s)')
        try: proc.stdin.close()
        except BrokenPipeError as exc:
            try: code=proc.wait(timeout=5)
            except subprocess.TimeoutExpired: code=proc.poll()
            report_ffmpeg_failure(proc,stderr_file,a.encoder)
            raise RuntimeError(f'RENDER_ERROR: FFmpeg menutup pipe saat finalisasi (exit {code})') from exc
        code=proc.wait()
        if code!=0:
            report_ffmpeg_failure(proc,stderr_file,a.encoder)
            raise RuntimeError(f'RENDER_ERROR: FFmpeg gagal (exit {code}, encoder {a.encoder}, preset {preset})')
        tmp.replace(a.output)
        a.output.with_suffix('.json').write_text(json.dumps(records),encoding='utf-8')
        print('DONE:',a.output)
    finally:
        cap.release()
        if proc and proc.poll() is None:
            proc.kill(); proc.wait()
        if stderr_file is not None: stderr_file.close()
        if tmp.exists(): tmp.unlink()
if __name__=='__main__': main()
