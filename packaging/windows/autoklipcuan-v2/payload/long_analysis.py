"""Bounded transcript analysis using existing validated model contract."""
import json
import clip_analysis as ca
MAX_CHUNKS=40
MAX_CUES=100
MAX_CHARS=12000
MAX_SPAN=300000
OVERLAP=3
def prepare_chunks(raw,duration,preset,goal,minimum,maximum,count):
    if preset not in ca.PRESETS or not isinstance(goal,str) or len(goal)>2000:raise ValueError('Prompt/preset invalid')
    if not all(type(x)is int for x in (minimum,maximum,count)) or not 5<=minimum<=maximum<=180 or not 1<=count<=10:raise ValueError('Durasi atau jumlah klip invalid')
    segments=ca.parse_subtitles(raw,duration)
    chunks=[];cursor=0
    while cursor<len(segments):
        if len(chunks)>=MAX_CHUNKS:raise ValueError('Transkrip melebihi 40 batch. Bagi sumber menjadi beberapa rentang.')
        # Include last few cues only if next new cue still fits.
        start=max(0,cursor-OVERLAP)
        first=segments[cursor]
        while start<cursor and first['end_ms']-segments[start]['start_ms']>MAX_SPAN:start+=1
        subset=[];chars=0;i=start
        while i<len(segments):
            s=segments[i];n=len(json.dumps(s,ensure_ascii=False))
            if subset and (len(subset)>=MAX_CUES or chars+n>MAX_CHARS or s['end_ms']-subset[0]['start_ms']>MAX_SPAN):break
            subset.append(s);chars+=n;i+=1
        if i<=cursor:
            start=cursor;subset=[first];i=cursor+1
        cursor=i
        data=dict(source_duration_ms=duration,preset=preset,user_goal=goal,min_duration_ms=minimum*1000,max_duration_ms=maximum*1000,max_clips=count,transcript_segments=subset)
        request='Parameter dan bukti transkrip JSON:\n'+json.dumps(data,ensure_ascii=False)+'\nStruktur output (nilai contoh bukan timecode nyata):\n'+json.dumps(ca.EXAMPLE,ensure_ascii=False)+'\nScore maksimum: hook 25, context 25, interest 25, payoff 15, goal_fit 10. Timeline maksimal 40, highlights maksimal 20, boleh kosong. Timecode absolut, kutip seluruh cue pendukung. Moment_type: '+', '.join(ca.MOMENTS)+'.'
        chunks.append(dict(data=data,request=request,coverage=ca.coverage(subset),segment_count=len(subset),available_count=len(subset),truncated=False))
    return dict(chunks=chunks,segments=segments,coverage=ca.coverage(segments),max_clips=count)
def overlaps(a,b):return a['start_ms']<b['end_ms'] and b['start_ms']<a['end_ms']
def select(rows,limit,ranking=False):
    # Model scores are editorial heuristics, not calibrated probabilities.
    order=sorted(rows,key=(lambda c:(-c['score'],c['start_ms'],c['end_ms'])) if ranking else (lambda c:(c['start_ms'],-c['end_ms'])))
    out=[]
    for x in order:
        if any(overlaps(x,y) for y in out):continue
        out.append(x)
        if len(out)>=limit:break
    return out if ranking else sorted(out,key=lambda c:c['start_ms'])
def merge(plan,completed,cancelled=False,errors=None):
    errors=errors or []
    verified=[]
    for i,result in completed:
        if type(i)is not int or not 0<=i<len(plan['chunks']) or i in [j for j,_ in verified]:raise ValueError('Duplicate/invalid batch')
        # Never accept results from elsewhere: revalidate the original raw output on its batch.
        verified.append((i,ca.validate(result,plan['chunks'][i])))
    clips=select([x for _,r in verified for x in r['clips']],plan['max_clips'],True)
    timeline=select([x for _,r in verified for x in r['timeline']],MAX_CHUNKS*40)
    highlights=select([x for _,r in verified for x in r['highlights']],MAX_CHUNKS*20)
    coverage=ca.coverage([s for i,_ in verified for s in plan['chunks'][i]['data']['transcript_segments']])
    supplied=sum(b-a for a,b in plan['coverage']);covered=sum(b-a for a,b in coverage)
    strategy={k:' | '.join(dict.fromkeys(r['strategy'][k] for _,r in verified))[:1000] or 'Belum tersedia' for k in ('education','storytelling','sales')}
    strategy.update(recommendation='none' if not clips else 'single_highlight' if len(clips)==1 else 'multiple_clips',notes=f'{len(verified)}/{len(plan["chunks"])} batch tervalidasi. Skor hanya penilaian editorial, bukan prediksi viral. Bukti transkrip saja.')
    return dict(result=dict(timeline=timeline,highlights=highlights,clips=clips,strategy=strategy),completed=len(verified),total=len(plan['chunks']),coverage_ms=covered,supplied_ms=supplied,partial=cancelled or len(verified)!=len(plan['chunks']),cancelled=cancelled,errors=errors)
