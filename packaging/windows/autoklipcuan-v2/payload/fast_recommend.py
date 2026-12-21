"""Fast deterministic suggestions from actual transcript cues, no language model."""
import json
import re
import clip_analysis as ca

WORD=re.compile(r"[^\W_]+",re.UNICODE)
HOOK={'kenapa','mengapa','gimana','bagaimana','ternyata','bayangkan','serius','apa','why','how','imagine','wait','because'}
PRESET_WORDS={
    'viral':{'ternyata','kenapa','serius','banget','kejutan','lucu','tapi','why','really','actually','but'},
    'education':{'belajar','cara','alasan','contoh','langkah','tutorial','tips','karena','how','example','because'},
    'storytelling':{'waktu','dulu','kemudian','akhirnya','cerita','pengalaman','tiba','then','story','finally'},
    'sales':{'produk','harga','manfaat','pelanggan','gratis','beli','diskon','product','price','value'},
    'gaming':{'game','main','menang','kalah','rank','level','lawan','kill','win','play','match'},
}

def tokens(text):return WORD.findall(text.lower())
def excerpt(text,limit=90):
    text=' '.join(text.split())
    if len(text)<=limit:return text
    return text[:limit].rsplit(' ',1)[0].rstrip()+'…' if ' ' in text[:limit] else text[:limit]+'…'

def recommend(rows,duration,a,b,minimum,maximum,count,preset,goal,cancelled=lambda:False):
    """Select distinct cue-backed windows using simple lexical/coverage heuristics."""
    if not 5<=minimum<=maximum<=180 or not 1<=count<=10:raise ValueError('Durasi/jumlah klip tidak valid')
    if not 0<=a<b<=duration:raise ValueError('Waktu sumber tidak valid')
    rows=[r for r in rows if a<=r['start_ms']<r['end_ms']<=b]
    rows.sort(key=lambda r:(r['start_ms'],r['end_ms'],r['id']))
    n=len(rows);low=minimum*1000;high=maximum*1000
    target=min(high,max(low,35000))
    words=[tokens(r['text']) for r in rows]
    goal_words={x for x in tokens(goal) if len(x)>=4}
    preferred=PRESET_WORDS.get(preset,set())
    candidates=[];anchor=-999999
    # At most one anchor per 1.25s. Bound per-window cue count to existing validator's cap.
    for i,first in enumerate(rows):
        if i%64==0 and cancelled():return None
        start=first['start_ms']
        if start-anchor<1250:continue
        anchor=start;end=start;spoken=0;word_count=0;matches=set();goal_matches=set();best=None
        opening=words[i]
        first_hook=min(25,8+4*len(HOOK.intersection(opening))+(5 if '?' in first['text'] else 0))
        for j in range(i,min(n,i+500)):
            r=rows[j];lo,hi=r['start_ms'],r['end_ms']
            if lo>end+2000 or lo-start>=high:break
            # A cue crossing the max boundary may be followed by a shorter overlapping cue.
            # Stop here rather than cut a cue or manufacture an endpoint.
            if hi-start>high:break
            if hi>end:spoken+=hi-max(lo,end);end=hi
            word_count+=len(words[j])
            matches.update(preferred.intersection(words[j]));goal_matches.update(goal_words.intersection(words[j]))
            length=end-start
            if length<low:continue
            density=spoken/max(1,length)
            components=dict(hook=first_hook,
                context=min(25,int(15*density)+min(10,word_count//8)),
                interest=min(25,8+3*len(matches)+min(8,word_count//12)),
                payoff=min(15,5+(5 if r['text'].rstrip().endswith(('.','!','?')) else 0)+int(5*density)),
                goal_fit=min(10,3+2*len(goal_matches)+len(matches)))
            score=sum(components.values())
            rank=(score-abs(length-target)/10000,-abs(length-target),-start)
            if best is None or rank>best[0]:
                best=(rank,j,end,components)
        if best is not None:
            rank,j,end,components=best
            candidates.append((rank,i,j,end,components))
    if cancelled():return None
    selected=[]
    for _,i,j,end,components in sorted(candidates,key=lambda x:x[0],reverse=True):
        start=rows[i]['start_ms']
        if any(start<c['end_ms'] and c['start_ms']<end for c in selected):continue
        first,last=rows[i]['text'],rows[j]['text']
        selected.append(dict(start_ms=start,end_ms=end,title='Potongan: '+excerpt(first,75),
          moment_type='question' if '?' in first else 'other',
          hook_suggestion=excerpt(first,180),ending_ideal=excerpt(last,180),
          reason='Rentang percakapan sesuai durasi; dipilih berdasarkan kesinambungan teks, kepadatan dialog, dan kata kunci.',
          score_components=components,evidence_ids=[r['id'] for r in rows[i:j+1]]))
        if len(selected)>=count:break
    selected.sort(key=lambda c:c['start_ms'])
    strategy=dict(education='Periksa konteks bila akan digunakan sebagai edukasi.',
        storytelling='Periksa kesinambungan pembuka dan penutup.',
        sales='Periksa relevansi sebelum membuat konten promosi.',
        recommendation='none' if not selected else 'single_highlight' if len(selected)==1 else 'multiple_clips',
        notes='Metode cepat berbasis aturan teks, bukan model AI. Skor adalah prioritas pencarian, bukan peluang viral.')
    prepared=dict(data=dict(source_duration_ms=duration,transcript_segments=rows,
                      min_duration_ms=low,max_duration_ms=high,max_clips=count))
    return ca.validate(json.dumps(dict(timeline=[],highlights=[],clips=selected,strategy=strategy),ensure_ascii=False),prepared)
