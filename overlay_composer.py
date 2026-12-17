"""LOGO-002: pure FFmpeg command composer; no filesystem writes."""
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

@dataclass(frozen=True)
class Logo:
    path: str
    x: float = 84
    y: float = 5
    size: float = 15
    opacity: float = 90
    start: float = 0
    end: float | None = None

    def __post_init__(self):
        for name, low, high in [('x',0,100),('y',0,100),('size',5,40),('opacity',0,100),('start',0,86400)]:
            v=getattr(self,name)
            if not isfinite(v) or not low <= v <= high: raise ValueError(name)
        if self.end is not None and (not isfinite(self.end) or not self.start < self.end <= 86400): raise ValueError('end')
        if Path(self.path).suffix.lower() not in ('.png','.jpg','.jpeg'): raise ValueError('format')

def compose(args, logo, *, width, height, audio_input=0):
    """Insert logo input before output options; retain existing encoder/audio map.
    Supports audited commands with one video map and optional simple -vf.
    width/height must be final frame dimensions, not source dimensions.
    """
    if logo is None: return list(args)
    if not isinstance(width,int) or not isinstance(height,int) or min(width,height)<2: raise ValueError('dimensions')
    out=list(args)
    if '-filter_complex' in out: raise ValueError('existing complex graph')
    idx=out.index('-map')
    if out[idx+1]!='0:v:0' or out[idx+2:idx+4]!=['-map',f'{audio_input}:a:0?']: raise ValueError('unexpected stream maps')
    inputs=out[:idx].count('-i')
    if inputs!=audio_input+1: raise ValueError('unexpected input count')
    vf='null'
    if '-vf' in out:
        pos=out.index('-vf'); vf=out[pos+1]; del out[pos:pos+2]; idx=out.index('-map')
    # Insert before output duration option, if present (FFmpeg option scoping).
    insertion=idx
    last_input=max(i for i,v in enumerate(out[:idx]) if v=='-i')
    if '-t' in out[last_input+2:idx]: insertion=out.index('-t',last_input+2,idx)
    maxw=max(1,round(width*logo.size/100)); maxh=max(1,round(height*logo.size/100))
    timing=f'gte(t,{logo.start:g})' if logo.end is None else f'gte(t,{logo.start:g})*lt(t,{logo.end:g})'
    graph=(f'[0:v:0]{vf}[base];[{inputs}:v:0]format=rgba,scale={maxw}:{maxh}:force_original_aspect_ratio=decrease,'
           f'format=rgba,colorchannelmixer=aa={logo.opacity/100:g}[brand];'
           f"[base][brand]overlay=x=(W-w)*{logo.x/100:g}:y=(H-h)*{logo.y/100:g}:eof_action=repeat:repeatlast=1:enable='{timing}'[branded]")
    out[insertion:insertion]=['-i',logo.path]
    idx=out.index('-map');out[idx:idx+2]=['-filter_complex',graph,'-map','[branded]']
    return out
