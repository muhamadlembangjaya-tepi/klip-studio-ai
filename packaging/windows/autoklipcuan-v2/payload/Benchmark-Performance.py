"""Actual installed Studio benchmark; synthetic local video, no user media or external upload."""
import argparse,ctypes,ctypes.wintypes as W,json,os,shutil,statistics,subprocess,tempfile,threading,time,urllib.request,uuid
from pathlib import Path
BASE='http://127.0.0.1:8000'
def api(path,body=None,content_type='application/json'):
    headers={'X-Klip':'1'}
    if body is not None:headers['Content-Type']=content_type
    if isinstance(body,dict):body=json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(BASE+'/api/'+path,data=body,headers=headers),timeout=30) as r:return json.load(r)
def upload(p):
    b='AKC'+uuid.uuid4().hex
    header=f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{p.name}"\r\nContent-Type: video/mp4\r\n\r\n'.encode()
    return api('import',header+p.read_bytes()+f'\r\n--{b}--\r\n'.encode(),'multipart/form-data; boundary='+b)
class Mem(ctypes.Structure):
    _fields_=[('dwLength',W.DWORD),('dwMemoryLoad',W.DWORD)]+[(n,ctypes.c_ulonglong) for n in ('ullTotalPhys','ullAvailPhys','ullTotalPageFile','ullAvailPageFile','ullTotalVirtual','ullAvailVirtual','ullAvailExtendedVirtual')]
def cpu_times():
    idle,k,u=W.FILETIME(),W.FILETIME(),W.FILETIME()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle),ctypes.byref(k),ctypes.byref(u)):return None
    val=lambda x:(x.dwHighDateTime<<32)+x.dwLowDateTime
    return val(idle),val(k)+val(u)
def ram():
    m=Mem();m.dwLength=ctypes.sizeof(m)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):return None
    return (m.ullTotalPhys-m.ullAvailPhys)/2**20
def nvidia():
    exe=shutil.which('nvidia-smi')
    if not exe:
        p=Path(os.environ.get('ProgramFiles','C:/Program Files'))/'NVIDIA Corporation'/'NVSMI'/'nvidia-smi.exe'
        if p.is_file():exe=str(p)
    if not exe:return None
    try:
        r=subprocess.run([exe,'--query-gpu=utilization.gpu,utilization.encoder,memory.used','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=2)
        if r.returncode:return None
        a=[line.split(',') for line in r.stdout.splitlines() if line.strip()]
        vals=[]
        for col in range(3):
            data=[]
            for row in a:
                try:data.append(float(row[col].strip()))
                except (ValueError,IndexError):pass
            vals.append(max(data) if data else None)
        return vals
    except (OSError,subprocess.TimeoutExpired):return None
def measure(stop,rows):
    prev=cpu_times()
    while not stop.is_set():
        now=cpu_times();cpu=None
        if prev and now and now[1]>prev[1]:cpu=100*(1-(now[0]-prev[0])/(now[1]-prev[1]))
        prev=now;memory=ram();gpu=nvidia()
        rows.append({'cpu':cpu,'ram':memory,'gpu':gpu[0] if gpu else None,'encoder':gpu[1] if gpu else None,'vram':gpu[2] if gpu else None})
        if stop.wait(1):break
def summarize(rows):
    def stat(name,func):
        v=[r[name] for r in rows if r[name] is not None]
        return round(func(v),2) if v else None
    return {'samples':len(rows),'system_cpu_avg_pct':stat('cpu',statistics.mean),'system_cpu_peak_pct':stat('cpu',max),'system_ram_peak_mib':stat('ram',max),'nvidia_gpu_peak_pct':stat('gpu',max),'nvidia_encoder_peak_pct':stat('encoder',max),'nvidia_vram_peak_mib':stat('vram',max)}
def phase(settings,force):
    rows=[];stop=threading.Event();thread=threading.Thread(target=measure,args=(stop,rows),daemon=True)
    initial=ram();thread.start();start=time.perf_counter()
    try:
        job=api('v2/export',{'clips':[settings],'force':force})['id']
        deadline=time.monotonic()+240
        while True:
            r=api('jobs/'+job)
            if r['status'] in ('completed','failed','cancelled'):break
            if time.monotonic()>deadline:
                api('jobs/'+job+'/cancel',{});raise RuntimeError('Benchmark timeout; cancellation requested')
            time.sleep(.25)
        elapsed=time.perf_counter()-start
        if r['status']!='completed':raise RuntimeError(str(r.get('errors',r['status'])))
    finally:stop.set();thread.join(timeout=4)
    metrics=summarize(rows);metrics['system_ram_initial_mib']=round(initial,2) if initial is not None else None
    file=r['files'][0];report=r.get('reports',{}).get(file,{})
    return {'elapsed_sec':round(elapsed,3),'media_sec':settings['end']-settings['start'],'file':file,'reused_count':r.get('reused_count'),'rendered_count':r.get('rendered_count'),'encoder_actual':report.get('encoder_actual'),'measurements':metrics}
def main():
    if os.name!='nt':raise SystemExit('Windows benchmark only')
    ap=argparse.ArgumentParser();ap.add_argument('--seconds',type=int,default=12,choices=(12,30,60));ap.add_argument('--resolution',type=int,default=1080,choices=(720,1080));ap.add_argument('--output',type=Path,required=True);args=ap.parse_args()
    api('health')
    with tempfile.TemporaryDirectory(prefix='AKC-Benchmark-') as td:
        p=Path(td)/('AKC-BENCHMARK-'+time.strftime('%Y%m%d-%H%M%S')+'.mp4')
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=1280x720:rate=30','-f','lavfi','-i','sine=frequency=420:sample_rate=44100','-t',str(args.seconds),'-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p','-c:a','aac',str(p)],check=True,timeout=120)
        source=upload(p)
        settings={'source_id':source['id'],'start':0,'end':args.seconds,'ratio':'9:16','layout':'crop','resolution':args.resolution,'encoder':'auto','hook':'AutoKlipCuan benchmark','hook_style':'headline','hook_seconds':3}
        print('BENCHMARK COLD RENDER...',flush=True);cold=phase(settings,True)
        print('BENCHMARK WARM CACHE...',flush=True);warm=phase(settings,False)
        ok=cold['rendered_count']==1 and warm['reused_count']==1 and cold['file']==warm['file']
        report={'qc':'PASS' if ok else 'FAIL','scope':'synthetic local media only; system-wide CPU/RAM, NVIDIA GPU counters if available; warm samples may be sparse','source_title':source['title'],'resolution':args.resolution,'cold':cold,'warm':warm,'speedup':round(cold['elapsed_sec']/warm['elapsed_sec'],2) if warm['elapsed_sec'] else None}
        args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps(report,indent=2));print('PERFORMANCE BENCHMARK '+report['qc'])
        print('REPORT:',args.output)
        if not ok:raise SystemExit(1)
if __name__=='__main__':main()
