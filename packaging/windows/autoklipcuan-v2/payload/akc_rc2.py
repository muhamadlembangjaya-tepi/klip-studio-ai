"""Pure RC2 helpers for recommendation parsing, keyframe expressions and caption effects."""
import json,re,math
from pathlib import Path

def extract(text,g,duration,count,max_clip_seconds=180):
    # Full paste: marked payload, explicit fenced array, or recommendation-labelled prose.
    raw=None
    marker=re.search(r'KLIP_JSON_BEGIN\s*(.*?)\s*KLIP_JSON_END',text,re.S)
    if marker:raw=marker.group(1)
    elif text.strip().startswith('['):raw=text.strip()
    else:
        for match in re.finditer(r'```(?:json)?\s*(\[.*?\])\s*```',text,re.S|re.I):
            try:
                candidate=json.loads(match.group(1))
                if candidate and all(isinstance(x,dict) and {'start','end','title'}<=set(x) for x in candidate):raw=match.group(1);break
            except ValueError:pass
    rows=[]
    if raw:
        try:rows=json.loads(re.sub(r'^\s*```(?:json)?\s*|\s*```\s*$','',raw.strip(),flags=re.I))
        except ValueError:raise ValueError('Jawaban JSON tidak lengkap; tempel seluruh hasil Gemini atau rekomendasi teks.')
    else:
        # Normalize markdown markup only; keep hashtag contents.
        clean=text.replace('**','').replace('__','')
        head=re.search(r'(?im)^\s*[^\w\n]*rekomendasi\s+(?:potongan|klip|shorts?)[^\n]*',clean)
        if not head:raise ValueError('Bagian rekomendasi klip tidak ditemukan. Tempel seluruh jawaban Gemini.')
        section=re.split(r'(?im)^\s*[^\w\n]*(?:catatan strategi|strategi konten|aturan penting|kesimpulan)\b',clean[head.end():],maxsplit=1)[0]
        blocks=list(re.finditer(r'(?im)^\s*(?:[#>* -]+\s*)?(?:\d+[.)]\s*)?(?:klip|potongan|clip)\s*\d+\b([^\n]*)',section))
        for i,b in enumerate(blocks):
            part=section[b.end():blocks[i+1].start() if i+1<len(blocks) else len(section)]
            row={}
            fields={}
            for m in re.finditer(r'(?im)^\s*[-*•> ]*([^:\n]{1,40})\s*[:：]\s*([^\n]+)',part):
                fields[m[1].strip().lower()]=m[2].strip()
            def pick(*names):
                return next((fields[n] for n in names if n in fields),'')
            time=pick('time','timecode','timestamp','waktu','rentang','durasi')
            times=re.search(g['PAT'],time or b[1])
            if times:row.update(start=times[1],end=times[2])
            else:row.update(start=pick('start','mulai','awal'),end=pick('end','selesai','akhir'))
            row.update(title=pick('judul','judul klip','title') or b[1].strip(' :-–—') or f'Klip {i+1}',
                description=pick('deskripsi','ringkasan','description'),category=pick('kategori','category'),
                hook=pick('spoken hook','hook','pembuka'),visual_hook=pick('visual hook','hook judul','judul hook','teks hook'),
                posting_title=pick('judul posting','posting title'),ending=pick('ending ideal','ending','penutup'),
                reason=pick('alasan','alasan kuat','reason'),tiktok=pick('caption tiktok','tiktok'),
                instagram=pick('caption instagram','instagram','caption ig'),facebook=pick('caption facebook','facebook','caption fb'),
                hashtags=pick('hashtag','hashtags'))
            rows.append(row)
    if not isinstance(rows,list) or not rows:raise ValueError('Tidak ada daftar rekomendasi valid.')
    parsed=g['gemini_import_r'](json.dumps(rows,ensure_ascii=False),duration,count,max_clip_seconds=max_clip_seconds)
    indexed={}
    for r in rows:
        try:indexed.setdefault((g['seconds'](r['start']),g['seconds'](r['end'])),r)
        except (TypeError,KeyError,ValueError,AttributeError):pass
    for c in parsed['clips']:
        r=indexed.get((c['start'],c['end']),{})
        for k,n in [('description',1000),('category',80),('visual_hook',160),('posting_title',160),('tiktok',1800),('instagram',1800),('facebook',1800),('hashtags',500)]:
            v=r.get(k,'')
            if k=='hashtags' and isinstance(v,list):v=' '.join(x for x in v if isinstance(x,str))
            c[k]=v.strip()[:n] if isinstance(v,str) else ''
        c['description']=c['description'] or c['reason']
        c['visual_hook']=c['visual_hook'] or c['title']
        c['posting_title']=c['posting_title'] or c['title']
    return parsed

def expr(keys,field,base,mode,dur):
    """Frame-local time expression; sorted unique keys, hold before/after."""
    if not keys:return str(base)
    a=sorted(keys,key=lambda k:k.t)
    if len({k.t for k in a})!=len(a) or a[-1].t>dur:raise ValueError('Keyframe duplikat atau di luar klip')
    if a[0].t>0:a.insert(0,type(a[0])(t=0,x=a[0].x,y=a[0].y,zoom=a[0].zoom))
    out=str(getattr(a[-1],field))
    for k,n in reversed(list(zip(a,a[1:]))):
        v=getattr(k,field);nv=getattr(n,field)
        transition=getattr(k,'transition',None) or mode
        u=f'((t-{k.t})/{n.t-k.t})'
        val=str(v) if transition=='hold' else f'({v}+({nv}-{v})*{u})'
        if transition=='ease':val=f'({v}+({nv}-{v})*{u}*{u}*(3-2*{u}))'
        out=f'if(lt(t,{n.t}),{val},{out})'
    return out

def animate_ass(path,mode):
    if mode in ('highlight','none'):return
    p=Path(path)
    s=p.read_text(encoding='utf8')
    # ASS event-local animations, no extra video pass.
    tags={'pop':r'{\fscx112\fscy112\t(0,120,\fscx100\fscy100)}',
          'bounce':r'{\fscx92\fscy92\t(0,70,\fscx110\fscy110)\t(70,160,\fscx100\fscy100)}',
          'fade':r'{\fad(70,60)}'}
    lines=[]
    for line in s.splitlines():
        if line.startswith('Dialogue:'):
            fields=line.split(',',9)
            if len(fields)==10:fields[9]=tags[mode]+fields[9];line=','.join(fields)
        lines.append(line)
    p.write_text('\n'.join(lines)+'\n',encoding='utf8')
