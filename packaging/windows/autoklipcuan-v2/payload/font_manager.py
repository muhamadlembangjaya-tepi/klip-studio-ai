"""Private font library; fontTools required for structural validation."""
from pathlib import Path
import hashlib, io, os, tempfile
from fontTools.ttLib import TTFont

MAX_BYTES=20*1024*1024

def install_font(root, data, filename):
    ext=Path(filename).suffix.lower()
    if ext not in ('.ttf','.otf') or not 0<len(data)<=MAX_BYTES:
        raise ValueError('Invalid font type or size')
    if data[:4] not in (b'\x00\x01\x00\x00',b'OTTO'):
        raise ValueError('Unsupported font signature')
    try:
        with TTFont(io.BytesIO(data),lazy=False) as font:
            font.ensureDecompiled()
            family=font['name'].getDebugName(16) or font['name'].getDebugName(1)
            style=font['name'].getDebugName(17) or font['name'].getDebugName(2)
            if not family or not font.getBestCmap(): raise ValueError('Missing font metadata')
    except Exception as exc: raise ValueError('Invalid font data') from exc
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    asset=hashlib.sha256(data).hexdigest()+ext
    dest=root/asset
    if not dest.exists():
        fd,tmp=tempfile.mkstemp(dir=root)
        try:
            with os.fdopen(fd,'wb') as f:f.write(data)
            os.replace(tmp,dest)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    return {'asset_id':asset,'family':family,'style':style or 'Regular'}
