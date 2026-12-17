"""V0.5.5.1 adaptive group framing; experimental speaker selection."""
import argparse, math, subprocess, json, tempfile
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
    p.add_argument('--camera-mode',choices=['adaptive','face_crop'],default='adaptive')
    p.add_argument('--face-target',choices=['largest','center','left','right'],default='largest')
    p.add_argument('--tracking-mode', choices=['legacy','smart'], default='legacy')
    p.add_argument('--style',choices=['natural','cinematic','dramatic'],default='cinematic')
    p.add_argument('--model',type=Path,default=Path(__file__).parent/'models/face_landmarker.task')
    p.add_argument('--logo-json',default=None)
    p.add_argument('--text-filter',default='')
    p.add_argument('--text-cwd',default=None)
    a=p.parse_args()
    smart_tracker=None; smart_speaker=None; face_selector=None
    if a.tracking_mode=='smart' or a.camera_mode=='face_crop':
        try:
            from .smart_tracking import SmartFaceTracker, SmartSpeaker
        except ImportError:
            from smart_tracking import SmartFaceTracker, SmartSpeaker
        smart_tracker=SmartFaceTracker(); smart_speaker=SmartSpeaker()
    if a.camera_mode=='face_crop':
        try:
            from .face_crop import FaceCropSelector, face_wide_fraction, contain_axis
        except ImportError:
            from face_crop import FaceCropSelector, face_wide_fraction, contain_axis
        face_selector=FaceCropSelector(a.face_target)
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
    if a.camera_mode=='adaptive':
        try:
            pcm=subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(a.video),'-t',str(a.seconds),'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1'],capture_output=True,check=True).stdout
        except subprocess.CalledProcessError as exc:
            print(exc.stderr.decode('utf-8',errors='replace')[-2000:],flush=True)
            raise RuntimeError(f'RENDER_ERROR: Decode audio sumber gagal (exit {exc.returncode})') from exc
        audio=np.frombuffer(pcm,dtype='<f4')
        if not len(audio): raise RuntimeError('RENDER_ERROR: Audio sumber kosong')
        if len(audio)/16000 < a.seconds-1.0:
            raise RuntimeError(f'RENDER_ERROR: Audio sumber tidak lengkap ({len(audio)/16000:.2f}s / {a.seconds:.2f}s)')
        rms=np.array([np.sqrt(np.mean(audio[i:i+1600]**2)) for i in range(0,len(audio),1600)])
        threshold=max(.002,min(float(np.percentile(rms,20))*2.5,float(np.percentile(rms,80))*.35))
    history={}; pending=None; pending_since=0.; last_switch=-10.
    opts=vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(a.model)),running_mode=vision.RunningMode.VIDEO,num_faces=8)
    tmp=a.output.with_suffix('.part.mp4'); proc=None; stderr_file=None; count=0; tracks={}; next_id=1; target=None; center=None; last=-1; records=[]; zoom=1.; shot_start=0.; wide=1.; clear_since=None; last_active=None; turns=deque(); group_until=0.
    try:
        with vision.FaceLandmarker.create_from_options(opts) as detector:
            while count/fps<a.seconds:
                ok,f=cap.read()
                if not ok: break
                h,w=f.shape[:2]; scale=min(1,960/max(h,w)); small=cv2.resize(f,(max(1,int(w*scale)),max(1,int(h*scale))))
                ts=max(last+1,round(count*1000/fps)); last=ts
                r=detector.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(small,cv2.COLOR_BGR2RGB)),ts)
                boxes=[]; mouths={}
                for lm in r.face_landmarks:
                    b=[max(0,min(w-1,int(min(q.x for q in lm)*w))),max(0,min(h-1,int(min(q.y for q in lm)*h))),max(0,min(w,int(max(q.x for q in lm)*w))),max(0,min(h,int(max(q.y for q in lm)*h)))]
                    if b[2]>b[0] and b[3]>b[1]:
                        boxes.append(b)
                        def dist(i,j): return math.hypot((lm[i].x-lm[j].x)*w,(lm[i].y-lm[j].y)*h)
                        if face_selector is None: mouths[tuple(b)]=dist(13,14)/max(1,dist(61,291))
                now=count/fps
                if smart_tracker is not None:
                    visible=smart_tracker.update(boxes,now,w,h)
                    tracks=smart_tracker.tracks
                else:
                    tracks,visible,next_id=update_tracks(tracks,boxes,count,next_id,w,h,max(1,round(fps)))
                    if target not in tracks: target=max(visible,key=lambda k:(visible[k][2]-visible[k][0])*(visible[k][3]-visible[k][1]),default=None)
                voiced=False if face_selector is not None else bool(rms[min(len(rms)-1,int(now*10))]>=threshold)
                scores={}
                for k,bx in (visible.items() if face_selector is None else []):
                    hist=history.setdefault(k,deque())
                    if smart_tracker is not None and hist and now-hist[-1][0]>max(.22,2.5/fps): hist.clear()
                    hist.append((now,mouths[tuple(bx)]))
                    while hist and hist[0][0]<now-.65: hist.popleft()
                    vals=np.array([v for _,v in hist])
                    if len(vals)>=max(3,int(fps*.2)):
                        scores[k]=float(np.percentile(vals,90)-np.percentile(vals,10))
                history={k:v for k,v in history.items() if k in tracks}
                if face_selector is not None:
                    target=face_selector.update(visible,tracks,now,w,h)
                    b=visible.get(target)
                    _,base_h=cinematic_size(w,h,1.,b)
                    desired_wide=face_wide_fraction(b,w,h,base_h)
                    want_wide=desired_wide>.99; ambiguous=False; confident=False
                elif smart_tracker is not None:
                    decision=smart_speaker.update(visible,tracks,scores,voiced,now)
                    target=decision['target']; want_wide=decision['want_wide']; desired_wide=decision['desired_wide']
                    ambiguous=decision['ambiguous']; confident=decision['confident']; shot_start=decision['shot_start']
                else:
                    ranked=sorted(scores,key=scores.get,reverse=True)
                    best=ranked[0] if ranked else None
                    confident=bool(voiced and best is not None and scores[best]>=.012 and (len(ranked)==1 or scores[best]>=scores[ranked[1]]*1.45+.004))
                    if confident and best!=last_active:
                        turns.append(now); last_active=best
                    while turns and turns[0]<now-4: turns.popleft()
                    if len(turns)>=3: group_until=now+2.5
                    ambiguous=bool(voiced and not confident)
                    want_wide=(not visible or (len(visible)>1 and (ambiguous or now<group_until or len(visible)>=3)))
                    if confident and not want_wide:
                        if clear_since is None: clear_since=now
                        if now-clear_since>=.65 and target!=best:
                            target=best; shot_start=now
                    elif want_wide: clear_since=None
                    if target not in visible: target=best if confident else next(iter(visible),None)
                    if len(visible)==1: target=next(iter(visible))
                    if want_wide: desired_wide=1.
                    elif not voiced: desired_wide=wide
                    else: desired_wide=0. if clear_since is not None and now-clear_since>=1.2 else wide
                wide+=(1-math.exp(-1/(fps*(.22 if desired_wide>wide else .65))))*(desired_wide-wide)
                if abs(wide-desired_wide)<.005: wide=desired_wide
                b=visible.get(target)
                max_zoom={'natural':1.,'cinematic':1.06,'dramatic':1.12}[a.style]
                max_zoom=min(max_zoom,max(1.,min(h,w*16/9)/1920))
                desired_zoom=max_zoom if face_selector is None and b and voiced and now-shot_start>=2.5 and not want_wide else 1.
                zoom+=(1-math.exp(-1/(fps*1.2)))*(desired_zoom-zoom)
                cw,ch=cinematic_size(w,h,zoom,b)
                desired=((b[0]+b[2])/2,(b[1]+b[3])/2+ch*.12) if b else (w/2,h/2)
                alpha=1-math.exp(-1/(fps*.42)); center=desired if center is None else tuple(x+alpha*(y-x) for x,y in zip(center,desired))
                # Smoothly expand the virtual viewport to fit the complete source.
                fit_h=max(h,w*16/9); vh=ch+(fit_h-ch)*wide; vw=vh*9/16
                cx=center[0]*(1-wide)+w/2*wide; cy=center[1]*(1-wide)+h/2*wide
                cx=max(vw/2,min(w-vw/2,cx)) if vw<=w else w/2
                cy=max(vh/2,min(h-vh/2,cy)) if vh<=h else h/2
                if face_selector is not None and b:
                    # Widen immediately if needed to avoid cutting a large detected face.
                    vh=min(fit_h,max(vh,(b[2]-b[0])*16/9,b[3]-b[1])); vw=vh*9/16
                    cx=contain_axis(cx,vw,b[0],b[2],w)
                    cy=contain_axis(cy,vh,b[1],b[3],h)
                x=cx-vw/2; y=cy-vh/2; cw=vw; ch=vh; fit=wide>.99
                # Render a single continuous transform, with black padding outside source.
                sx=1080/vw; sy=1920/vh
                matrix=np.array([[sx,0,-x*sx],[0,sy,-y*sy]],dtype=np.float32)
                out=cv2.warpAffine(f,matrix,(1080,1920),flags=cv2.INTER_LANCZOS4,borderMode=cv2.BORDER_CONSTANT)
                if proc is None:
                    cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s','1080x1920','-r',str(fps),'-i','pipe:0','-i',str(a.video),'-map','0:v:0','-map','1:a:0?','-c:v',a.encoder,*encoder_options,'-pix_fmt',pixel_format,'-c:a','aac','-b:a','192k','-shortest','-movflags','+faststart',str(tmp)]
                    if logo is not None:cmd=compose(cmd,logo,width=1080,height=1920,audio_input=1)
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
                records.append({'time_ms':ts,'target':target,'visible_ids':list(visible),'crop':[x,y,cw,ch],'fit':fit,'zoom':round(min(h,w*16/9)/ch,3),'audio_gate':voiced,'mouth_scores':scores,'wide_fraction':round(wide,3),'ambiguous':ambiguous,'confident':confident,'tracking_mode':'smart' if face_selector is not None else a.tracking_mode,'camera_mode':a.camera_mode,'face_target':a.face_target if face_selector is not None else None})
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
