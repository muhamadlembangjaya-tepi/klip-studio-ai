"""Conservative local render cache. Reuse only a verified, unchanged previous final file."""
import hashlib,json,re,uuid
from pathlib import Path

NAME=re.compile(r'^[a-f0-9]{12}_\d{3,}\.mp4$')
def file_stamp(path):
    p=Path(path);s=p.stat()
    return {'path':str(p.resolve()),'size':s.st_size,'mtime_ns':s.st_mtime_ns}

def digest(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()).hexdigest()

def atomic_json(path,value):
    tmp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        tmp.write_text(json.dumps(value,ensure_ascii=True),encoding='utf-8');tmp.replace(path)
    finally:tmp.unlink(missing_ok=True)

def render_key(source,offset,settings,engine,assets=()):
    # language affects ASR, but subtitle text itself affects render. Keep other options conservative.
    settings=dict(settings);settings.pop('language',None);settings.pop('source_id',None)
    return digest({'version':1,'source':file_stamp(source),'offset':offset,'settings':settings,'engine':engine,'assets':list(assets)})

def match(index,folder,key,probe,width,height,duration,audio):
    try:
        row=json.loads((index/(key+'.json')).read_text(encoding='utf-8'));name=row['name']
        if not isinstance(name,str) or not NAME.fullmatch(name):return None
        p=folder/name
        if not p.is_file() or p.is_symlink() or file_stamp(p)!=row['stamp']:return None
        m=probe(p)
        if (m['width'],m['height'])!=(width,height) or abs(m['duration']-duration)>1 or (audio and not m['audio']):return None
        return name,{**row['report'],**m,'cache_hit':True}
    except Exception:return None
def store(index,folder,key,name,report):
    if not NAME.fullmatch(name):raise ValueError('invalid output name')
    p=folder/name
    if p.is_symlink() or not p.is_file():raise ValueError('invalid output')
    index.mkdir(parents=True,exist_ok=True)
    atomic_json(index/(key+'.json'),{'name':name,'stamp':file_stamp(p),'report':report})
