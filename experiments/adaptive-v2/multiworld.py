#!/usr/bin/env python3
"""Real local async socket waits + CPU work, same core budget. Not HTTP/Zend integration."""
import argparse, asyncio, hashlib, json, os, pathlib, statistics, subprocess, tempfile, threading, time
p=argparse.ArgumentParser();p.add_argument('--php',default='php');p.add_argument('--count',type=int,default=256);p.add_argument('--repeats',type=int,default=2);p.add_argument('--output',type=pathlib.Path,required=True);p.add_argument('--soak',action='store_true');p.add_argument('--timeout',type=int,default=180);a=p.parse_args()
assert a.count>=64 and a.count%2==0 and a.repeats>=1
cores=sorted(os.sched_getaffinity(0)); assert len(cores)>=2
server_cores=cores[:min(4,max(2,len(cores)//2))]; infra_cores=cores[len(server_cores):] or cores
os.sched_setaffinity(0,infra_cores)
src=pathlib.Path(__file__).resolve().with_name('multiworld.php')
a.output.mkdir(parents=True,exist_ok=True)
def digest(n):
    s='saker-cpu'
    for _ in range(n):s=hashlib.sha256(s.encode()).hexdigest()
    return s
expected={k:digest(k) for k in [0,500,3500]};route=hashlib.sha256(b'route-17').hexdigest()
def cpu(u):
    return sum(u.get('ru_'+k+'.tv_sec',0)+u.get('ru_'+k+'.tv_usec',0)/1e6 for k in ['utime','stime'])
def kind_at(workload,n,count):
    if workload=='phase':return 'io' if n<count//2 else 'cpu'
    if workload=='pulse':return ('io','cpu','mixed','cpu')[(n//128)%4]
    return workload
def trial(workload,processes,policy,worlds,repeat):
    with tempfile.TemporaryDirectory(prefix='saker-mw-') as d:
        root=pathlib.Path(d);sock=root/'io.sock';gate=root/'go';ready=threading.Event();stop=threading.Event();errors=[];served=[]
        async def handle(reader,writer):
            try:
                line=await asyncio.wait_for(reader.readline(),2)
                assert line.endswith(b'\n') and len(line)<=64
                await asyncio.sleep(.005)
                writer.write(line);await writer.drain();served.append(line)
            except Exception as e:errors.append(str(e))
            finally:writer.close();await writer.wait_closed()
        async def upstream():
            server=await asyncio.start_unix_server(handle,path=str(sock));ready.set()
            async with server:
                while not stop.is_set():await asyncio.sleep(.005)
        thread=threading.Thread(target=lambda:asyncio.run(upstream()),daemon=True);thread.start()
        assert ready.wait(5),'upstream not ready'
        procs=[]; files=[]
        try:
            for i in range(processes):
                # Same total allowed CPU budget; one worker per selected core.
                count=a.count//processes+(i<a.count%processes)
                logfile=(a.output/f'{repeat}-{workload}-{processes}-{policy}-{worlds}-{i}.json').open('w+');files.append(logfile)
                proc=subprocess.Popen(['taskset','-c',str(server_cores[i]),a.php,'-d','opcache.enable_cli=0',str(src),str(sock),str(gate),str(i),str(count),policy,workload,str(worlds)],stdout=logfile,stderr=subprocess.PIPE,text=True)
                procs.append((proc,count))
            deadline=time.monotonic()+10
            while not all((root/f'go.{i}.ready').exists() for i in range(processes)):
                assert all(p.poll() is None for p,_ in procs) and time.monotonic()<deadline,'worker startup'
                time.sleep(.002)
            start=time.perf_counter();gate.touch()
            # Poll all processes; wall time includes every completed worker.
            while any(p.poll() is None for p,_ in procs):
                if time.perf_counter()-start>a.timeout:raise RuntimeError('trial timeout')
                time.sleep(.001)
            elapsed=time.perf_counter()-start
            rows=[]; seen=set();lat=[]
            for i,((proc,count),f) in enumerate(zip(procs,files)):
                assert proc.returncode==0,proc.stderr.read()
                f.seek(0);row=json.load(f);assert row['count']==count and len(row['results'])==count
                assert row['peak_active']<=worlds and row['peak_cap']<=worlds
                for n,res in enumerate(row['results']):
                    identity=f'{i}-{n}'; kind=kind_at(workload,n,count)
                    it={'io':0,'mixed':500,'cpu':3500}[kind]
                    assert res['id']==identity and identity not in seen and res['digest']==expected[it] and res['route']==route,res
                    seen.add(identity);lat.append(res['us'])
                row.pop('results');rows.append(row)
            want_io=sum(kind_at(workload,n,count)!='cpu' for _,count in procs for n in range(count))
            assert len(seen)==a.count and len(served)==want_io and len(set(served))==want_io and not errors,(len(served),want_io,errors)
            lat.sort()
            result=dict(workload=workload,processes=processes,policy=policy,max_worlds=worlds,repeat=repeat,requests=a.count,rps=a.count/elapsed,p99_service_us=lat[min(len(lat)-1,int(.99*len(lat)))],cpu_seconds=sum(cpu(r['usage']) for r in rows),worker_peak_php_bytes=sum(r['peak_php_bytes'] for r in rows),io_completed=want_io,workers=rows)
            print(json.dumps(result),flush=True);return result
        finally:
            for proc,_ in procs:
                if proc.poll() is None:proc.kill();proc.wait()
            for f in files:f.close()
            stop.set();thread.join(5)
results=[]
try:
    for repeat in range(a.repeats):
        modes=[(1,'serial',1),(len(server_cores),'serial',1),(len(server_cores),'fixed',8),(len(server_cores),'fixed',32),(len(server_cores),'adaptive',32),(len(server_cores),'adaptive-v2',32)]
        if a.soak:modes=[m for m in modes if m[1] in ('fixed','adaptive','adaptive-v2') and m[2]==32]
        if repeat%2:modes.reverse()
        for workload in (['io','mixed','pulse'] if a.soak else ['cpu','io','mixed','phase','pulse']):
            for processes,policy,worlds in modes:results.append(trial(workload,processes,policy,worlds,repeat))
finally:
    (a.output/'summary.json').write_text(json.dumps(dict(scope='explicit fixture state; real local socket read waits; no HTTP or embedded Zend isolation',server_cores=server_cores,infra_cores=infra_cores,php=subprocess.check_output([a.php,'-v'],text=True),results=results),indent=2))
assert len(results)==(9 if a.soak else 30)*a.repeats
