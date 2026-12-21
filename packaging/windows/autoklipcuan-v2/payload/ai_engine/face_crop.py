"""Clip-local subject lock for vertical face framing; no audio or personal identity."""
import math
POLICIES=('largest','center','left','right')
def center(b):return ((b[0]+b[2])/2,(b[1]+b[3])/2)
def area(b):return (b[2]-b[0])*(b[3]-b[1])
class FaceCropSelector:
    def __init__(self,policy='largest',acquire=.25):
        if policy not in POLICIES or not .1<=acquire<=1:raise ValueError('Invalid face target policy')
        self.policy=policy;self.acquire=acquire;self.target=None;self.pending=None
        self.since=0.;self.last_time=None
    def choose(self,visible,w,h):
        def key(k):
            b=visible[k];x,y=center(b)
            if self.policy=='left':return (x,-area(b),k)
            if self.policy=='right':return (-x,-area(b),k)
            if self.policy=='center':return (math.hypot((x-w/2)/w,(y-h/2)/h),-area(b),k)
            return (-area(b),math.hypot((x-w/2)/w,(y-h/2)/h),k)
        return min(visible,key=key,default=None)
    def update(self,visible,known,now,width,height):
        if not math.isfinite(now) or now<0 or width<=0 or height<=0 or (self.last_time is not None and now<=self.last_time):
            raise ValueError('Invalid face crop frame')
        self.last_time=now
        if self.target in known:
            self.pending=None
            return self.target if self.target in visible else None
        self.target=None
        best=self.choose(visible,width,height)
        if best is None:self.pending=None;return None
        if best!=self.pending:self.pending=best;self.since=now;return None
        if now-self.since>=self.acquire:
            self.target=best;self.pending=None;return best
        return None

def face_wide_fraction(box,w,h,crop_h):
    """Open viewport for large faces; return full-source fit when target absent."""
    if box is None: return 1.
    fit_h=max(h,w*16/9)
    room=max((box[2]-box[0])*1.25*16/9,(box[3]-box[1])*1.35,crop_h)
    if fit_h<=crop_h:return 0.
    return min(1.,max(0.,(room-crop_h)/(fit_h-crop_h)))

def contain_axis(center, extent, low, high, source):
    """Preserve smooth center unless it would cut the visible target."""
    lo=max(extent/2,high-extent/2)
    hi=min(source-extent/2,low+extent/2)
    if extent>=source:return source/2
    if lo>hi:return max(extent/2,min(source-extent/2,(low+high)/2))
    return max(lo,min(hi,center))
