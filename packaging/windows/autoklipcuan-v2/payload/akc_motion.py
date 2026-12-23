"""AutoKlipCuan motion typography, one libass filter; no extra video render pass."""
import json,math,re,shutil
from pathlib import Path
from functools import lru_cache

CAPTIONS={
 'pop_kuning':dict(name='Pop Kuning',niche='Motivasi · bisnis',font='anton',px=96,words=4,y=66,active='#FFE600',sample='SATU LANGKAH'),
 'minimal_bersih':dict(name='Minimal Bersih',niche='Podcast · edukasi',font='tt500',px=58,words=5,y=66,active='#FFFFFF',sample='mulai hari ini'),
 'kotak_ungu':dict(name='Kotak Ungu',niche='Tutorial · tips',font='tt900',px=76,words=4,y=66,active='#7B3FF2',sample='INI CARANYA'),
 'blur_reveal':dict(name='Blur Reveal',niche='Storytelling',font='tt900',px=76,words=4,y=66,active='#FFFFFF',sample='semua berubah'),
 'serif_aksen':dict(name='Serif Aksen',niche='Lifestyle · personal brand',font='tt500',px=70,words=4,y=66,active='#FFD9A0',sample='hidup lebih baik'),
 'karaoke_hijau':dict(name='Karaoke Hijau',niche='Cerita cepat · musik',font='tt900',px=76,words=4,y=66,active='#38F5A0',sample='terus melangkah'),
 'satu_kata':dict(name='Satu Kata',niche='Punchline',font='anton',px=150,words=1,y=66,active='#FFFFFF',sample='BERANI'),
 'neon_malam':dict(name='Neon Malam',niche='Gaming · hiburan',font='tt900',px=76,words=4,y=66,active='#FF4FD8',sample='LEVEL BARU'),
}
HOOKS={
 'label_putih':dict(name='Label Putih',niche='Semua niche',font='tt900',px=70,y=9,sample='Jangan mulai sebelum tahu ini'),
 'stempel_merah':dict(name='Stempel Merah',niche='Peringatan · fakta',font='tt900',px=84,y=9,sample='STOP! KAMU RUGI'),
 'balas_komentar':dict(name='Balas Komentar',niche='Tanya jawab · podcast',font='tt800',px=59,y=9,sample='Pertanyaan asli'),
 'zoom_tabrak':dict(name='Zoom Tabrak',niche='Punchline · reaksi',font='tt900',px=88,y=40,sample='TERNYATA SALAH'),
 'bar_penasaran':dict(name='Bar Penasaran',niche='Listicle · rahasia',font='tt800',px=66,y=9,sample='Tunggu sampai poin ke-3'),
 'judul_sinematik':dict(name='Judul Sinematik',niche='Dokumenter · kisah hidup',font='serif',px=92,y=9,sample='Hari ketika semuanya berubah'),
}
FONT_FILES={
 'anton':('Anton','anton/Anton-Regular.ttf'),
 'tt500':('AKC TikTok Sans 500','tiktoksans/AKC-TikTokSans-500.ttf'),
 'tt800':('AKC TikTok Sans 800','tiktoksans/AKC-TikTokSans-800.ttf'),
 'tt900':('AKC TikTok Sans 900','tiktoksans/AKC-TikTokSans-900.ttf'),
 'serif':('Instrument Serif','instrumentserif/InstrumentSerif-Italic.ttf'),
}

def clean(t):
    return re.sub(r'[\x00-\x1f]',' ',str(t)).translate(str.maketrans({'{':'(', '}':')','\\':'／'}))
def norm(t):return ' '.join(str(t).split())
def stamp(ms):
    cs=max(0,round(ms/10))
    return f'{cs//360000}:{cs//6000%60:02}:{cs//100%60:02}.{cs%100:02}'
def rgb(c):return c[5:7]+c[3:5]+c[1:3]
def color(c,n=1):return f'\\{n}c&H{rgb(c).upper()}&'
def alpha(opacity):return f'\\alpha&H{round((1-opacity)*255):02X}&'
def scale(w,h):return min(w/1080,h/1920)
def clamp(v,lo,hi):return max(lo,min(hi,v)) if hi>=lo else (lo+hi)/2
def bounded_center(v,half,extent):
    return clamp(v,half+extent*.025,extent-half-extent*.025)
def zoom_limit(w,h,x,y,lw,size,stroke,u):
    return max(1,min(2.6,(max(0,min(x,w-x)-w*.025-6*u))/max(1,lw/2+stroke+size*.10),(max(0,min(y,h-y)-h*.025))/max(1,size*.82)))

@lru_cache(maxsize=16)
def font_metrics(path):
    from fontTools.ttLib import TTFont
    with TTFont(path) as f:
        return f['head'].unitsPerEm,f.getBestCmap(),dict(f['hmtx'].metrics),(f['hhea'].ascent-f['hhea'].descent)/f['head'].unitsPerEm

def measure(font_dir,key,text,size):
    upm,cmap,metrics,_=font_metrics(str(font_dir/FONT_FILES[key][1]))
    return max(size*.15,size*sum(metrics.get(cmap.get(ord(c),'.notdef'),(upm*.5,0))[0] for c in text)/upm)

def word_groups(rows,word_cues,limit,max_words):
    # Match exact edited cue text and milliseconds. Never silently treat interpolation as ASR timing.
    indexed={(r['start_ms'],r['end_ms'],norm(r['text'])):r['words'] for r in word_cues}
    for i,r in enumerate(rows):
        a,b=r['start_ms'],min(r['end_ms'],limit,rows[i+1]['start_ms'] if i+1<len(rows) else limit)
        text=norm(r['text']);parts=text.split()
        if b<=a or not parts:continue
        exact=indexed.get((r['start_ms'],r['end_ms'],text),[])
        valid=len(exact)==len(parts) and all(x['text']==t for x,t in zip(exact,parts))
        if valid:
            last=a
            for x in exact:
                if not a<=last<=x['start_ms']<x['end_ms']<=r['end_ms']:valid=False;break
                last=x['end_ms']
        words=[]
        for k,t in enumerate(parts):
            lo,hi=(exact[k]['start_ms'],exact[k]['end_ms']) if valid else (round(a+(b-a)*k/len(parts)),round(a+(b-a)*(k+1)/len(parts)))
            lo=max(a,lo);hi=min(b,hi)
            if hi>lo:words.append(dict(t=clean(t),a=lo,b=hi))
        for k in range(0,len(words),max_words):
            group=words[k:k+max_words]
            if group:yield group

class Ass:
    def __init__(self,w,h,fonts,folder):
        self.w=w;self.h=h;self.font_dir=fonts;self.folder=folder;self.lines=[];self.used=set()
    def ev(self,a,b,tag,text,layer=1):
        if round(b/10)<=round(a/10):return
        self.lines.append(f'Dialogue: {layer},{stamp(a)},{stamp(b)},Motion,,0,0,0,,{{{tag}}}{text}')
    def text(self,a,b,x,y,key,size,text,extra='',layer=2,shift=0,shift_to=0,shift_ms=120):
        self.used.add(key);family=FONT_FILES[key][0]
        size*=font_metrics(str(self.font_dir/FONT_FILES[key][1]))[3]
        italic=r'\i1' if key=='serif' else r'\i0'
        tag=f'\\an5\\pos({x:.2f},{y:.2f})\\fn{family}\\fs{max(1,size):.2f}\\bord0\\shad0\\q2{italic}{extra}'
        if shift or shift_to:tag=tag.replace(f'\\pos({x:.2f},{y:.2f})',f'\\move({x+shift:.2f},{y:.2f},{x+shift_to:.2f},{y:.2f},0,{shift_ms})')
        self.ev(a,b,tag,clean(text),layer)
    def rect(self,a,b,x,y,w,h,c,extra='',opacity=1,layer=0):
        w,h=max(1,round(w)),max(1,round(h))
        self.ev(a,b,f'\\an5\\pos({x:.2f},{y:.2f})\\bord0\\shad0{color(c)}{alpha(opacity)}{extra}\\p1',f'm 0 0 l {w} 0 {w} {h} 0 {h}',layer)
    def save(self):
        if not self.lines:return ''
        header=f'''[Script Info]
ScriptType: v4.00+
PlayResX: {self.w}
PlayResY: {self.h}
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Motion,Arial,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
'''
        path=self.folder/'motion.ass';path.write_text(header+'\n'.join(self.lines)+'\n',encoding='utf8')
        dest=self.folder/'motionfonts';dest.mkdir(exist_ok=True)
        for k in self.used:
            src=self.font_dir/FONT_FILES[k][1];shutil.copyfile(src,dest/src.name)
        return 'ass=filename=motion.ass:fontsdir=motionfonts'

def render_captions(ass,q,rows,dur):
    style=q.caption_style;spec=CAPTIONS[style];u=scale(ass.w,ass.h)
    n=1 if style=='satu_kata' else q.caption_words
    for group in word_groups(rows,[r.model_dump() if hasattr(r,'model_dump') else r for r in q.word_cues],round(dur*1000),n):
        cap_scale=q.caption_scale if q.caption_scale is not None else q.caption_size/5
        size=spec['px']*u*cap_scale
        base=spec['font'];gap=.22*size
        def widths(sz):
            return [max(measure(ass.font_dir,base,x['t'],sz)* (1.18 if style in ('pop_kuning','neon_malam','satu_kata') else 1),measure(ass.font_dir,'serif',x['t'],sz*1.55) if style=='serif_aksen' else measure(ass.font_dir,'tt800',x['t'],sz) if style=='minimal_bersih' else 0)+(.22*sz if style=='kotak_ungu' else 0) for x in group]
        ws=widths(size);total=sum(ws)+gap*(len(ws)-1)
        factor=min(1,ass.w*.80/max(1,total),ass.h*.8/max(1,size*2.2));size*=factor;gap*=factor;ws=[x*factor for x in ws]
        halfw=total*factor/2+size*.13;halfh=size*1.10
        cx=bounded_center(ass.w*q.caption_x/100,halfw,ass.w)
        x=cx-total*factor/2
        centers=[]
        for v in ws:centers.append(x+v/2);x+=v+gap
        y=bounded_center(ass.h*q.caption_y/100,halfh,ass.h)
        for active,word in enumerate(group):
            a,b=word['a'],word['b']
            # Keep group in place through brief gaps, but remove active highlights after the actual end.
            windows=[(a,b,active)]
            if active+1<len(group) and 0<group[active+1]['a']-b<=350:windows.append((b,group[active+1]['a'],-1))
            for lo,hi,on in windows:
                for i,xw in enumerate(group):
                    selected=i==on;spoken=i<=active
                    if style=='blur_reveal' and i>active:continue
                    font=base;sz=size;c='#FFFFFF';extra='';stroke=max(1,size*.055)
                    if style=='pop_kuning':
                        stroke=12*u*cap_scale*factor
                        if selected:c=spec['active'];extra=r'\fscx115\fscy115\frz3\t(0,120,\fscx100\fscy100\frz0)'
                    elif style=='minimal_bersih':
                        font='tt800' if selected else 'tt500';stroke=0;extra=alpha(1 if selected else .55)
                        ass.text(lo,hi,centers[i],y+2*u,font,sz,xw['t'],color('#000000')+alpha(.65)+f'\\blur{max(1,16*u):.2f}',0)
                    elif style=='kotak_ungu':
                        stroke=0
                        if selected:ass.rect(lo,hi,centers[i],y,ws[i]+.12*size,size*1.18,'#7B3FF2',r'\frz2\fscx94\fscy94\t(0,120,\fscx100\fscy100)')
                    elif style=='blur_reveal':
                        stroke=0
                        if selected:
                            extra=f'\\blur{5*u:.2f}\\t(0,120,\\blur0)'
                            # libass uses move in place of pos.
                            ass.used.add(font)
                            tag=f'\\an5\\move({centers[i]:.2f},{y+.6*sz:.2f},{centers[i]:.2f},{y:.2f},0,120)\\fn{FONT_FILES[font][0]}\\fs{sz*font_metrics(str(ass.font_dir/FONT_FILES[font][1]))[3]:.2f}\\bord1\\shad0{color(c)}{extra}'
                            ass.ev(lo,hi,tag,xw['t'],2);continue
                    elif style=='serif_aksen' and selected:font='serif';sz*=1.55;c=spec['active'];stroke=max(1,sz*.025)
                    elif style=='karaoke_hijau':
                        c=spec['active'] if spoken else '#FFFFFF'
                        if not spoken:extra=alpha(.4)
                    elif style=='satu_kata':
                        stroke=max(1,size*.075);extra=r'\fscx40\fscy40\t(0,145,\fscx112\fscy112)\t(145,250,\fscx100\fscy100)'
                    elif style=='neon_malam':
                        c=spec['active'] if selected else '#FFFFFF'
                        ass.text(lo,hi,centers[i],y,font,sz,xw['t'],color('#00E5FF')+color('#00E5FF',3)+f'\\bord{max(2,sz*.06):.2f}\\blur{max(2,sz*.10):.2f}',0)
                        if selected:extra=r'\fscx110\fscy110\t(0,120,\fscx100\fscy100)'
                    ass.text(lo,hi,centers[i],y,font,sz,xw['t'],color(c)+color('#000000',3)+f'\\bord{stroke:.2f}'+extra)

def wrap_lines(ass,key,text,size,width):
    words=clean(text).split();lines=[];line=''
    for word in words:
        trial=(line+' '+word).strip()
        if line and measure(ass.font_dir,key,trial,size)>width:lines.append(line);line=word
        else:line=trial
    if line:lines.append(line)
    return lines

def render_hook(ass,q,dur):
    style=q.hook_style;spec=HOOKS[style];u=scale(ass.w,ass.h);size=spec['px']*u*q.hook_scale
    end=round(min(dur,q.hook_seconds)*1000);font=spec['font'];text=clean(q.hook).strip()
    if not text or end<=0:return
    if style=='balas_komentar' and not q.hook_comment_verified:raise ValueError('Balas Komentar hanya untuk komentar asli. Konfirmasi komentar sebelum export.')
    maxw=ass.w*.80
    lines=wrap_lines(ass,font,text,size,maxw)
    while len(lines)>4 and size>10*u:
        size*=.90;lines=wrap_lines(ass,font,text,size,maxw)
    if not lines:return
    size*=min(1,maxw/max(measure(ass.font_dir,font,l,size) for l in lines),ass.h*.86/max(1,size*(1.22*len(lines)+2)))
    lineh=size*1.22;block=lineh*len(lines)
    halfw=min(ass.w*.46,max(measure(ass.font_dir,font,l,size) for l in lines)/2+size*.48)
    halfh=block/2+size*.82
    x=bounded_center(ass.w*q.hook_x/100,halfw,ass.w)
    default_y=ass.h*.40 if style=='zoom_tabrak' else ass.h*spec['y']/100+block/2+(size*.72 if style=='balas_komentar' else 0)
    cy=bounded_center(default_y if q.hook_y is None else ass.h*q.hook_y/100,halfh,ass.h)
    y0=cy-block/2
    pop=r'\fscx70\fscy70\t(0,300,\fscx105\fscy105)\t(300,450,\fscx100\fscy100)'
    if style in ('balas_komentar','bar_penasaran'):
        bw=min(ass.w*.86,max(measure(ass.font_dir,font,l,size) for l in lines)+size*.75)
        ycard=y0+block/2
        if style=='balas_komentar':
            ass.rect(0,end,x,ycard-size*.34,bw,block+size*.95,'#FFFFFF',pop)
            ass.text(0,end,x,y0-size*.38,'tt500',size*.58,'Membalas komentar',color('#53606B')+pop)
        else:
            ass.rect(0,end,x,ycard+size*.10,bw,block+size*.48,'#000000',opacity=.70)
            by=y0+block+size*.16;bh=max(2,size*.09);left=x-bw/2
            ass.rect(0,end,x,by,bw,bh,'#FFE600',f'\\clip({int(left)},{int(by-bh)},{int(left)+1},{int(by+bh)})\\t(0,{end},\\clip({int(left)},{int(by-bh)},{int(left+bw)},{int(by+bh)}))',layer=1)
    for i,line in enumerate(lines):
        y=y0+lineh*(i+.5);lw=measure(ass.font_dir,font,line,size)
        c='#FFFFFF';extra='';stroke=max(1,size*.045)
        if style=='label_putih':
            ass.rect(0,end,x,y,lw+size*.65,lineh*.95,'#FFFFFF',pop);c='#111111';stroke=0;extra=pop
        elif style=='stempel_merah':
            extra=pop+r'\frz3';stroke=0;ass.rect(0,end,x,y,lw+size*.65,lineh*.98,'#E8132D',extra)
        elif style=='balas_komentar':c='#151A20';stroke=0;extra=pop
        elif style=='zoom_tabrak':
            stroke=max(1,size*.07)
            # Three short horizontal movements, synchronized with the uninterrupted zoom.
            for a,b,d0,d1 in ((0,40,-6,6),(40,80,6,-4),(80,120,-4,0),(120,500,0,0),(500,end,0,0)):
                if a>=end or b<=a:continue
                peak=zoom_limit(ass.w,ass.h,x,y,lw,size,stroke,u)*100
                def z(t):return peak-(peak-100)*min(1,t/500)
                def bl(t):return 8*u*(1-min(1,t/500))
                tag=color(c)+color('#000000',3)+f'\\bord{stroke:.2f}\\fscx{z(a):.2f}\\fscy{z(a):.2f}\\blur{bl(a):.2f}\\t(0,{b-a},\\fscx{z(b):.2f}\\fscy{z(b):.2f}\\blur{bl(b):.2f})'
                ass.text(a,min(b,end),x,y,font,size,line,tag,shift=d0*u,shift_to=d1*u,shift_ms=b-a)
            continue
        elif style=='judul_sinematik':
            extra=f'\\clip(0,0,{int(x-lw/2)},{ass.h})\\t(0,1000,\\clip(0,0,{int(x+lw/2)},{ass.h}))';stroke=max(1,size*.025)
        ass.text(0,end,x,y,font,size,line,color(c)+color('#000000',3)+f'\\bord{stroke:.2f}'+extra)

def create_motion(q,rows,root,folder,w,h,dur):
    ass=Ass(w,h,root/'static'/'akc-fonts',folder)
    if q.caption_style in CAPTIONS and rows:render_captions(ass,q,rows,dur)
    if q.hook_style in HOOKS and q.hook.strip():render_hook(ass,q,dur)
    return ass.save()
