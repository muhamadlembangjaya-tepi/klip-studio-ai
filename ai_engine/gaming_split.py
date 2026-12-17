"""Manual, source-relative gaming split framing (CPU stage 1)."""
from dataclasses import dataclass
from overlay_composer import compose

@dataclass(frozen=True)
class Region:
    x:int
    y:int
    w:int
    h:int

@dataclass(frozen=True)
class Gaming:
    gameplay:Region
    facecam:Region
    gameplay_percent:int
    order:str
    gameplay_fit:str
    facecam_fit:str

def validate_gaming(raw):
    keys={'gameplay','facecam','gameplay_percent','order','gameplay_fit','facecam_fit'}
    if type(raw) is not dict or set(raw)!=keys:raise ValueError('Konfigurasi Gaming Split tidak lengkap')
    def region(v):
        if type(v) is not dict or set(v)!={'x','y','w','h'} or any(type(n) is not int for n in v.values()):
            raise ValueError('Region harus berupa persentase bulat')
        r=Region(**v)
        if not (0<=r.x<=95 and 0<=r.y<=95 and 5<=r.w<=100-r.x and 5<=r.h<=100-r.y):
            raise ValueError('Region keluar dari batas video (min 5%)')
        return r
    share=raw['gameplay_percent']
    if type(share) is not int or not 50<=share<=85:raise ValueError('Porsi gameplay 50–85%')
    order=raw['order'];gf=raw['gameplay_fit'];ff=raw['facecam_fit']
    if order not in ('gameplay_top','facecam_top') or gf not in ('fit','fill') or ff not in ('fit','fill'):
        raise ValueError('Mode Gaming Split tidak valid')
    return Gaming(region(raw['gameplay']),region(raw['facecam']),share,order,gf,ff)

def panel_heights(g):
    gameplay=2*round(1920*g.gameplay_percent/200)
    return gameplay,1920-gameplay

def _panel(r,height,fit):
    # Expressions use decoded input dimensions; the percentages are validated integers.
    # Crop aligned to even pixels; independent of actual decoded resolution.
    crop=f"crop=w='max(2,trunc(iw*{r.w}/200)*2)':h='max(2,trunc(ih*{r.h}/200)*2)':x='trunc(iw*{r.x}/200)*2':y='trunc(ih*{r.y}/200)*2'"
    if fit=='fit':
        scale=f'scale=1080:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,pad=1080:{height}:(ow-iw)/2:(oh-ih)/2:color=black'
    else:
        scale=f'scale=1080:{height}:force_original_aspect_ratio=increase:force_divisible_by=2:flags=lanczos,crop=1080:{height}'
    return crop+','+scale+',setsar=1'

def split_graph(g,label='branded'):
    a,b=panel_heights(g)
    refs='[game][cam]' if g.order=='gameplay_top' else '[cam][game]'
    return ('[0:v:0]split=2[game_src][cam_src];'
            f'[game_src]{_panel(g.gameplay,a,g.gameplay_fit)}[game];'
            f'[cam_src]{_panel(g.facecam,b,g.facecam_fit)}[cam];'
            f'{refs}vstack=inputs=2[{label}]')

def compose_gaming(args,g,logo=None):
    out=list(args)
    if '-vf' in out or '-filter_complex' in out:raise ValueError('Gaming split requires unfiltered command')
    if logo is not None:
        out=compose(out,logo,width=1080,height=1920)
        i=out.index('-filter_complex')+1
        prefix='[0:v:0]null[base]'
        if not out[i].startswith(prefix):raise ValueError('Unexpected logo graph')
        out[i]=split_graph(g,'base')+out[i][len(prefix):]
    else:
        i=out.index('-map')
        if out[i+1:i+4]!=['0:v:0','-map','0:a:0?']:raise ValueError('Unexpected stream map')
        out[i:i+2]=['-filter_complex',split_graph(g),'-map','[branded]']
    i=out.index('-filter_complex')
    out[i:i]=['-filter_complex_threads','1']
    return out
