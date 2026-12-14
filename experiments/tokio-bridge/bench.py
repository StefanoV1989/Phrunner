import argparse,hashlib,json,os,pathlib,resource,subprocess,time
from concurrent.futures import ThreadPoolExecutor
p=argparse.ArgumentParser();p.add_argument('--arm',required=True,choices=['tokio']);p.add_argument('--repeat',type=int,required=True,choices=[0,1,2]);p.add_argument('--output',type=pathlib.Path,required=True);p.add_argument('--count',type=int,default=512);p.add_argument('--soak',action='store_true');p.add_argument('--timeout',type=int,default=120);a=p.parse_args()
a.output.mkdir(parents=True,exist_ok=True)
root=pathlib.Path(__file__).parent;cores=sorted(os.sched_getaffinity(0));assert len(cores)>=2
client_cores=cores[:2];server_cores=cores[2:3] or client_cores
engines=['fiber','amp','fiber-tokio','amp-tokio']
count=a.count;assert count>=2 and count%2==0;rows=[];failures=[]
def usage():
    r=resource.getrusage(resource.RUSAGE_CHILDREN);return r.ru_utime+r.ru_stime
def digest(work):
    v='saker'
    for _ in range(500 if work=='mixed' else 0):v=hashlib.sha256(v.encode()).hexdigest()
    return v
with (a.output/'server.log').open('w') as err:
    server=subprocess.Popen(['taskset','-c',','.join(map(str,server_cores)),'python3','-u',str(root/'server.py')],stdout=subprocess.PIPE,stderr=err,text=True)
    try:
        port=int(server.stdout.readline())
        modes=([('serial',1)] if not a.soak else [])+[(e,w) for e in engines for w in ((32,64) if a.soak else (8,32))]
        workloads=[('io',5),('io',20),('mixed',5)] if a.soak else [('io',0),('io',5),('io',20),('mixed',5)]
        if a.repeat%2:modes.reverse();workloads.reverse()
        for work,delay in workloads:
            for engine,width in modes:
                procs=[];start_cpu=usage();start=time.monotonic()
                try:
                    for i,core in enumerate(client_cores):
                        cmd=['taskset','-c',str(core),'php','-d','ffi.enable=1','-d','opcache.enable_cli=0',str(root/'socket.php'),engine,str(count//2),str(width),work,str(i),str(port),str(delay)]
                        procs.append(subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        pending=[pool.submit(x.communicate,timeout=a.timeout) for x in procs]
                        outputs=[x.result() for x in pending]
                    elapsed=time.monotonic()-start;lat=[];metadata=[];expected=digest(work)
                    for i,(proc,(out,err)) in enumerate(zip(procs,outputs)):
                        if proc.returncode:raise RuntimeError(f'{engine}: {err[-2000:]} {out[-1000:]}')
                        if err.strip():raise RuntimeError(f'{engine}: unexpected stderr: {err[-2000:]}')
                        obj=json.loads(out);results=obj.pop('results');assert len(results)==count//2
                        for j,r in enumerate(results):
                            assert r['id']==f'{i}-{j}' and r['digest']==expected,r
                            lat.append(r['service_us'])
                        metadata.append(obj)
                    lat.sort();assert len(lat)==count
                    row=dict(arm=a.arm,engine=engine,width=width,workers=2,repeat=a.repeat,work=work,delay_ms=delay,rps=count/elapsed,p50_service_us=lat[len(lat)//2],p99_service_us=lat[min(len(lat)-1,int(.99*len(lat)))],client_cpu_seconds=usage()-start_cpu,peak_php_bytes=sum(x['peak_php_bytes'] for x in metadata),metadata=metadata)
                    rows.append(row);print(json.dumps(row),flush=True)
                except Exception as exc:
                    failures.append(dict(engine=engine,width=width,work=work,delay=delay,error=str(exc)));print('FAILED',failures[-1],flush=True)
                    if len(failures)>=3:raise
                finally:
                    for proc in procs:
                        if proc.poll() is None:proc.kill();proc.communicate()
    finally:
        server.terminate();server.wait(timeout=5)
        (a.output/'summary.json').write_text(json.dumps(dict(scope='TCP loopback echo per operation; synthetic service delays but actual socket transfers; fixed waves; startup included; two client CPUs, server separate when available',client_cores=client_cores,server_cores=server_cores,rows=rows,failures=failures),indent=2))
assert not failures and len(rows)==len(modes)*len(workloads)
