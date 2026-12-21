"""Local, clip-scoped geometric face tracking and conservative speaker selection.
No facial embeddings, identity recognition, external APIs, or persistent identities.
"""
from dataclasses import dataclass
from collections import deque
from functools import lru_cache
import math

def _center(b):
    return ((b[0]+b[2])/2, (b[1]+b[3])/2)

def _area(b):
    return (b[2]-b[0])*(b[3]-b[1])

def _iou(a,b):
    overlap=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return overlap/max(1,_area(a)+_area(b)-overlap)

@dataclass
class _Track:
    box:tuple
    time:float
    vx:float=0.
    vy:float=0.

    def predicted(self,now):
        dt=min(.5,max(0.,now-self.time))
        dx,dy=self.vx*dt,self.vy*dt
        return (self.box[0]+dx,self.box[1]+dy,self.box[2]+dx,self.box[3]+dy)

class SmartFaceTracker:
    def __init__(self,ttl=1.,max_faces=8,max_tracks=24):
        if not (0<ttl<=2 and 1<=max_faces<=8 and max_faces<=max_tracks<=32):
            raise ValueError('Invalid tracking bounds')
        self.ttl=ttl;self.max_faces=max_faces;self.max_tracks=max_tracks
        self.tracks={};self.next_id=1;self.last_time=None;self.dimensions=None

    def update(self,boxes,now,width,height):
        if not math.isfinite(now) or now<0 or width<=0 or height<=0:
            raise ValueError('Invalid tracking frame')
        if self.last_time is not None and now<=self.last_time:
            raise ValueError('Nonmonotonic tracking time')
        if self.dimensions!=(width,height):
            self.tracks.clear();self.dimensions=(width,height)
        self.last_time=now
        self.tracks={k:t for k,t in self.tracks.items() if now-t.time<=self.ttl}
        valid=[]
        for b in boxes:
            if len(b)!=4 or not all(math.isfinite(x) for x in b):continue
            if not (0<=b[0]<b[2]<=width and 0<=b[1]<b[3]<=height):continue
            valid.append(tuple(b))
        valid=sorted(set(valid),key=lambda b:(-_area(b),b))[:self.max_faces]
        valid.sort()
        ids=sorted(self.tracks)
        diag=math.hypot(width,height)
        costs=[]
        for k in ids:
            tr=self.tracks[k];p=tr.predicted(now)
            x,y=_center(p);dt=now-tr.time
            size=math.sqrt(_area(tr.box))
            gate=min(diag*.18,max(diag*.022,size*.95)+min(dt,.6)*diag*.10)
            row=[]
            for b in valid:
                bx,by=_center(b);d=math.hypot(x-bx,y-by)
                ratio=_area(b)/_area(tr.box)
                if d>gate or not .40<=ratio<=2.5:row.append(None);continue
                c=.66*d/gate+.24*(1-_iou(p,b))+.10*abs(math.log(ratio))
                row.append(c if c<.94 else None)
            costs.append(row)
        # Optimal bounded assignment (at most 8 boxes), not order-dependent greedy.
        @lru_cache(maxsize=None)
        def solve(i,mask):
            if i==len(ids):return (0.,())
            tail,assign=solve(i+1,mask)
            best=(tail+1.,(-1,)+assign)
            for j,c in enumerate(costs[i]):
                if c is None or mask&(1<<j):continue
                tail,assign=solve(i+1,mask|(1<<j))
                candidate=(tail+c,(j,)+assign)
                if candidate<best:best=candidate
            return best
        _,matches=solve(0,0)
        solve.cache_clear()
        visible={};used=set()
        for k,j in zip(ids,matches):
            if j<0:continue
            b=valid[j];old=self.tracks[k];dt=max(.001,now-old.time)
            x,y=_center(old.box);bx,by=_center(b)
            vx=(bx-x)/dt;vy=(by-y)/dt
            speed=math.hypot(vx,vy)
            if speed>diag*.8:
                factor=diag*.8/speed;vx*=factor;vy*=factor
            self.tracks[k]=_Track(b,now,.40*old.vx+.60*vx,.40*old.vy+.60*vy)
            visible[k]=b;used.add(j)
        for j,b in enumerate(valid):
            if j in used:continue
            k=self.next_id;self.next_id+=1
            self.tracks[k]=_Track(b,now);visible[k]=b
        if len(self.tracks)>self.max_tracks:
            stale=sorted((k for k in self.tracks if k not in visible),key=lambda k:(self.tracks[k].time,k))
            for k in stale[:len(self.tracks)-self.max_tracks]:del self.tracks[k]
        return visible

class SmartSpeaker:
    def __init__(self):
        self.target=None;self.pending=None;self.pending_since=0.
        self.last_switch=-10.;self.clear_since=None;self.wide=True
        self.turns=deque();self.last_leader=None;self.group_until=0.;self.last_time=None

    def update(self,visible,known,scores,voiced,now):
        if not math.isfinite(now) or now<0 or (self.last_time is not None and now<=self.last_time):
            raise ValueError('Invalid speaker time')
        self.last_time=now
        if self.target not in known:
            self.target=max(visible,key=lambda k:(_area(visible[k]),-k),default=None)
            self.last_switch=now;self.pending=None;self.clear_since=None
        ranked=sorted((k for k in visible if k in scores and math.isfinite(scores[k])),key=lambda k:(-scores[k],k))
        best=ranked[0] if ranked else None
        confident=bool(voiced and best is not None and scores[best]>=.012 and
            (len(ranked)==1 or scores[best]>=scores[ranked[1]]*1.45+.004))
        if confident and best!=self.last_leader:
            self.turns.append(now);self.last_leader=best
            while self.turns and self.turns[0]<now-4:self.turns.popleft()
            if len(self.turns)>=3:self.group_until=now+2.5
        ambiguous=bool(voiced and not confident)
        force_wide=not visible or self.target not in visible or (
            len(visible)>1 and (ambiguous or len(visible)>=3 or now<self.group_until))
        if force_wide:
            self.pending=None;self.clear_since=None;self.wide=True
        else:
            if confident and best!=self.target:
                if self.pending!=best:
                    self.pending=best;self.pending_since=now
                elif now-self.pending_since>=.65 and now-self.last_switch>=1.5:
                    self.target=best;self.last_switch=now;self.pending=None
                self.clear_since=None
                # Do not zoom or jump toward an unconfirmed candidate.
            else:
                self.pending=None
                if len(visible)==1 or (confident and best==self.target):
                    if self.clear_since is None:self.clear_since=now
                    delay=.35 if len(visible)==1 else 1.2
                    if now-self.clear_since>=delay:self.wide=False
                else:self.clear_since=None
        shown=self.target if self.target in visible else None
        return dict(target=shown,want_wide=force_wide or self.wide or self.pending is not None,
                    desired_wide=1. if self.wide else 0.,confident=confident,ambiguous=ambiguous,
                    shot_start=self.last_switch)
