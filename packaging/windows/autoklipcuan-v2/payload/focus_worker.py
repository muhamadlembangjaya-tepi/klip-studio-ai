"""Optional CPU-only focus suggestions. No identity recognition or audio inference."""
import argparse, json, math, statistics, sys
from pathlib import Path

def clamp(x, lo=0., hi=1.): return min(hi,max(lo,x))

def position(cx, cy, sw, sh, ratio):
    ow,oh=ratio
    k=max(ow/sw,oh/sh)
    # At minimum zoom, frame the face toward the upper part and leave body room.
    cw,ch=ow/(k*sw),oh/(k*sh)
    x=clamp((cx-cw*.5)/(1-cw)) if cw<.999999 else .5
    y=clamp((cy-ch*.30)/(1-ch)) if ch<.999999 else .5
    return round(x*100,3), round(y*100,3)

def choose(faces, previous, target, sw, sh, ratio):
    if not faces:return None
    # If all visible faces fit the crop with margin, use their group center.
    cw=min(1,ratio[0]/ratio[1]*sh/sw)
    left=min(x for x,y,w,h in faces);right=max(x+w for x,y,w,h in faces)
    if target=='auto' and right-left<=cw*.83:
        return ((left+right)/2, min(y+h*.45 for x,y,w,h in faces))
    if target=='left':f=min(faces,key=lambda b:b[0]+b[2]/2)
    elif target=='right':f=max(faces,key=lambda b:b[0]+b[2]/2)
    elif previous is not None:
        # Keep a nearby visible subject within a scene rather than switch every sample.
        nearest=min(faces,key=lambda b:math.hypot(b[0]+b[2]/2-previous[0],b[1]+b[3]*.45-previous[1]))
        d=math.hypot(nearest[0]+nearest[2]/2-previous[0],nearest[1]+nearest[3]*.45-previous[1])
        f=nearest if d<.24 else max(faces,key=lambda b:b[2]*b[3])
    else:f=max(faces,key=lambda b:b[2]*b[3])
    return (f[0]+f[2]/2,f[1]+f[3]*.45)

def suggest(samples, sw, sh, ratio, target='auto', limit=24):
    """Samples are (clip seconds, normalized face boxes, approximate cut flag)."""
    if not samples:raise ValueError('Tidak ada frame yang dapat dianalisis.')
    shots=[]
    for t,faces,cut in samples:
        if cut or not shots:shots.append([])
        shots[-1].append((t,faces))
    groups=[]; detected=0; prior=None
    for shot in shots:
        pts=[];selected=None;prev=None
        for t,faces in shot:
            face=choose(faces,selected,target,sw,sh,ratio)
            if face:
                detected+=1;selected=face
                xy=position(*face,sw,sh,ratio)
                if prev is not None:
                    # Ignore small jitter, move gradually toward the observation.
                    xy=tuple(prev[i] if abs(xy[i]-prev[i])<3 else prev[i]*.65+xy[i]*.35 for i in range(2))
                prev=xy
            pts.append((t,prev))
        first=next((v for _,v in pts if v is not None),prior)
        # If a shot has no faces, retain last known framing, never fabricate motion.
        current=first or (50.,50.)
        seq=[]
        for t,xy in pts:
            if xy is not None:current=xy
            seq.append((t,current))
        groups.append(seq);prior=current
    if detected==0:raise ValueError('Wajah tidak ditemukan. Gunakan Fokus orang (klik).')
    # Before the first detected face, use its shot start or neutral for earlier shots.
    # Keep each cut anchor plus a final point only where a shot actually moves.
    def build(tolerance, min_step):
        out=[]
        for n,seq in enumerate(groups):
            a,xy=seq[0]; t=0. if n==0 else a
            keys=[dict(t=round(t,3),x=round(xy[0],3),y=round(xy[1],3),zoom=1,transition='ease')]
            for t,xy in seq[1:]:
                last=keys[-1]
                if t-last['t']>=min_step and max(abs(xy[0]-last['x']),abs(xy[1]-last['y']))>=tolerance:
                    keys.append(dict(t=round(t,3),x=round(xy[0],3),y=round(xy[1],3),zoom=1,transition='ease'))
            t,xy=seq[-1];last=keys[-1]
            if t>last['t']+.1 and max(abs(xy[0]-last['x']),abs(xy[1]-last['y']))>=tolerance:
                keys.append(dict(t=round(t,3),x=round(xy[0],3),y=round(xy[1],3),zoom=1,transition='ease'))
            # Hold outgoing at the end of a shot; never ease across the hard cut.
            keys[-1]['transition']='hold';out.extend(keys)
        return out
    keys=[]
    for tol,step in [(6,.8),(9,1.2),(14,2),(20,3),(35,5),(101,999)]:
        keys=build(tol,step)
        if len(keys)<=limit:break
    if len(keys)>limit:raise ValueError('Terlalu banyak pergantian adegan. Pilih klip lebih pendek atau gunakan Fokus orang (klik).')
    return dict(keyframes=keys, samples=len(samples), detected=detected, shots=len(shots))

def scan(path,offset,duration,ratio,target):
    import cv2
    import numpy as np
    detector=cv2.CascadeClassifier(str(Path(cv2.data.haarcascades)/'haarcascade_frontalface_default.xml'))
    if detector.empty():raise RuntimeError('Model deteksi wajah tidak tersedia')
    cv2.setNumThreads(2)
    cap=cv2.VideoCapture(path)
    try:
        if not cap.isOpened():raise ValueError('Video tidak dapat dibaca untuk Smart Focus.')
        fps=float(cap.get(cv2.CAP_PROP_FPS))
        if not math.isfinite(fps) or not 1<=fps<=240:raise ValueError('FPS video tidak valid.')
        if offset>0 and not cap.set(cv2.CAP_PROP_POS_MSEC,offset*1000):raise ValueError('Tidak dapat mencari awal klip.')
        step=max(1,round(fps*max(.40,duration/320)))
        frames=max(1,math.ceil(duration*fps));samples=[];prev_small=None;prev_hist=None
        sw=sh=None
        for i in range(frames):
            if not cap.grab():break
            if i%step:continue
            ok,frame=cap.retrieve()
            if not ok:continue
            sh,sw=frame.shape[:2]
            factor=min(1.,480/max(sw,sh));small=cv2.resize(frame,(max(1,round(sw*factor)),max(1,round(sh*factor))))
            gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
            tiny=cv2.resize(gray,(32,18)).astype(np.float32)
            hist=cv2.calcHist([gray],[0],None,[16],[0,256]).ravel();hist=hist/max(1.,float(hist.sum()))
            diff=float(np.mean(np.abs(tiny-prev_small))) if prev_small is not None else 0.
            hdiff=float(np.abs(hist-prev_hist).sum()/2) if prev_hist is not None else 0.
            cut=diff>53 or (diff>30 and hdiff>.24)
            prev_small=tiny;prev_hist=hist
            gh,gw=gray.shape
            faces=detector.detectMultiScale(cv2.equalizeHist(gray),scaleFactor=1.12,minNeighbors=5,minSize=(max(18,int(gw*.035)),max(18,int(gh*.035))))
            norm=[(float(x)/gw,float(y)/gh,float(w)/gw,float(h)/gh) for x,y,w,h in faces]
            samples.append((min(duration-.001,i/fps),norm,cut))
        if not sw or not sh:raise ValueError('Tidak ada frame untuk analisis.')
        return suggest(samples,sw,sh,ratio,target)
    finally:cap.release()

def main():
    p=argparse.ArgumentParser();p.add_argument('media');p.add_argument('offset',type=float);p.add_argument('duration',type=float);p.add_argument('ratio');p.add_argument('target',choices=('auto','left','right'))
    a=p.parse_args()
    if not 0<=a.offset or not 1<=a.duration<=600:raise ValueError('Rentang tidak valid')
    ratio=tuple(map(int,a.ratio.split(':')))
    if len(ratio)!=2 or min(ratio)<=0:raise ValueError('Rasio tidak valid')
    print(json.dumps(scan(a.media,a.offset,a.duration,ratio,a.target),ensure_ascii=True))
if __name__=='__main__':
    try:main()
    except Exception as e:print(str(e),file=sys.stderr);sys.exit(1)
