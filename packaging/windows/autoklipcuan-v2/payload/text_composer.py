"""Static/timed drawtext alpha. Caller must run FFmpeg with cwd=workspace.
Only generated ASCII relative asset paths enter the filter graph.
"""
from dataclasses import dataclass
from pathlib import Path
import re, math, uuid, shutil

@dataclass(frozen=True)
class TextLayer:
    text:str
    font_id:str
    x:float=50
    y:float=75
    size:float=5
    opacity:float=100
    color:str='#ffffff'
    outline:int=2
    shadow:int=0
    background:bool=False
    start:float=0
    end:float|None=None
    align:str='center'
    def __post_init__(self):
        if not isinstance(self.text,str) or not 1<=len(self.text)<=2000 or '\x00' in self.text:raise ValueError('text')
        if not re.fullmatch(r'[a-f0-9]{64}\.(ttf|otf)',self.font_id):raise ValueError('font_id')
        if not re.fullmatch(r'#[a-fA-F0-9]{6}',self.color):raise ValueError('color')
        for k,lo,hi in [('x',0,100),('y',0,100),('size',1,30),('opacity',0,100),('start',0,86400)]:
            v=getattr(self,k)
            if not math.isfinite(v) or not lo<=v<=hi:raise ValueError(k)
        if self.end is not None and (not math.isfinite(self.end) or not self.start<self.end<=86400):raise ValueError('end')
        if self.align not in ('left','center','right'):raise ValueError('align')
        for v in (self.outline,self.shadow):
            if type(v) is not int or not 0<=v<=20:raise ValueError('effect')

def prepare_filters(layers,font_root,workspace):
    if len(layers)>10:raise ValueError('max 10 layers')
    workspace=Path(workspace);workspace.mkdir(parents=True,exist_ok=True)
    filters=[]
    for layer in layers:
        src=Path(font_root)/layer.font_id
        if not src.is_file():raise ValueError('Font not installed')
        token=uuid.uuid4().hex
        font='font_'+token+src.suffix;txt='text_'+token+'.txt'
        shutil.copyfile(src,workspace/font)
        (workspace/txt).write_text(layer.text,encoding='utf-8')
        timing=f'gte(t,{layer.start:g})' if layer.end is None else f'gte(t,{layer.start:g})*lt(t,{layer.end:g})'
        x={'left':f'w*{layer.x/100:g}','center':f'w*{layer.x/100:g}-tw/2','right':f'w*{layer.x/100:g}-tw'}[layer.align]
        filters.append(f"drawtext=fontfile={font}:textfile={txt}:expansion=none:fontsize=h*{layer.size/100:g}:fontcolor=0x{layer.color[1:]}:alpha={layer.opacity/100:g}:x='max(0,min(w-tw,{x}))':y='max(0,min(h-th,h*{layer.y/100:g}-th/2))':borderw={layer.outline}:bordercolor=black:shadowx={layer.shadow}:shadowy={layer.shadow}:box={int(layer.background)}:boxcolor=black@0.65:boxborderw=8:enable='{timing}'")
    return ','.join(filters)


def append_text(args, filters):
    out=list(args)
    if not filters:return out
    if '-filter_complex' in out:
        i=out.index('-filter_complex')+1
        if not out[i].endswith('[branded]'):raise ValueError('unexpected graph')
        out[i]+=';[branded]'+filters+'[texted]'
        out[out.index('-map')+1]='[texted]'
    elif '-vf' in out:
        i=out.index('-vf')+1;out[i]+=','+filters
    else:
        i=out.index('-map');out[i:i]=['-vf',filters]
    return out
