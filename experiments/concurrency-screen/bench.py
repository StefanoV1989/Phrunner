#!/usr/bin/env python3
"""Matched timer/CPU scheduler screening, not HTTP or full request isolation."""
import argparse,hashlib,json,os,pathlib,resource,statistics,subprocess,time
p=argparse.ArgumentParser();p.add_argument('--arm',required=True,choices=['native','amp','swoole','openswoole','parallel']);p.add_argument('--output',type=pathlib.Path,required=True);p.add_argument('--count',type=int,default=256);a=p.parse_args()
assert a.count>=64 and a.count%2==0
cores=sorted(os.sched_getaffinity(0));assert len(cores)>=2
server=cores[:2];os.sched_setaffinity(0,cores[2:] or cores)
a.output.mkdir(parents=True,exist_ok=True);script=pathlib.Path(__file__).with_name('scheduler.php')
engines={'native':['fiber'],'amp':['amp'],'swoole':['swoole'],'openswoole':['openswoole-native','openswoole-fiber'],'parallel':['parallel']}[a.arm]
def digest(n):
    v='saker'
    for _ in range(n):v=hashlib.sha256(v.encode()).hexdigest()
    return v
expected={w:digest(n) for w,n in [('switch',0),('timer',0),('cpu',3500),('mixed',500)]}
def usage():
    r=resource.getrusage(resource.RUSAGE_CHILDREN);return r.ru_utime+r.ru_stime
def run(engine,workers,width,work,repeat):
    procs=[];start_cpu=usage();start=time.monotonic()
    try:
        for i in range(workers):
            args=['taskset','-c',str(server[i]),'php','-d','opcache.enable_cli=0',str(script),engine,str(a.count//workers),str(width),work,str(i)]
            procs.append(subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
        rows=[];lat=[];seen=set()
        for i,proc in enumerate(procs):
            out,err=proc.communicate(timeout=45)
            if proc.returncode:raise RuntimeError(f'{engine}: {err[-2000:]} {out[-1000:]}')
            row=json.loads(out);values=row.pop('results');assert len(values)==a.count//workers
            for n,x in enumerate(values):
                assert x['id']==f'{i}-{n}' and x['id'] not in seen and x['digest']==expected[work],x
                seen.add(x['id']);lat.append(x['service_us'])
            rows.append(row)
        wall=time.monotonic()-start;assert len(seen)==a.count
        lat.sort()
        result=dict(engine=engine,workers=workers,width=width,work=work,repeat=repeat,requests=a.count,rps=a.count/wall,p99_service_us=lat[min(len(lat)-1,int(.99*len(lat)))],cpu_seconds=usage()-start_cpu,peak_php_bytes=sum(r['peak_php_bytes'] for r in rows),worker_metadata=rows)
        print(json.dumps(result),flush=True);return result
    finally:
        for proc in procs:
            if proc.poll() is None:proc.kill();proc.communicate()
rows=[];failures=[]
try:
    for repeat in range(2):
        modes=[('serial',1,1),('serial',2,1)]
        for e in engines:
            modes += [(e,1,1),(e,2,1)] if e=='parallel' else [(e,1,8),(e,2,8),(e,1,32),(e,2,32)]
        if repeat:modes.reverse()
        for work in ['switch','cpu','timer','mixed']:
            for e,n,w in modes:
                try:rows.append(run(e,n,w,work,repeat))
                except Exception as exc:
                    failures.append(dict(engine=e,workers=n,width=w,work=work,repeat=repeat,error=str(exc)));print('FAILED',failures[-1],flush=True)
                    # A broken backend is not a valid zero-RPS measurement.
                    if len(failures)>=3:raise
finally:
    (a.output/'summary.json').write_text(json.dumps(dict(scope='CLI fixed waves, explicit timer waits, no actual DB/HTTP; startup included; different runner arms normalize to own serial controls; PHP allocator peak not RSS',cores=server,arm=a.arm,results=rows,failures=failures),indent=2))
assert not failures
