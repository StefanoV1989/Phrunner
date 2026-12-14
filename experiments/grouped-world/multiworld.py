#!/usr/bin/env python3
"""Real local async socket waits + CPU work, same core budget. Not HTTP/Zend integration."""
import argparse, asyncio, hashlib, json, os, pathlib, statistics, subprocess, tempfile, threading, time
p=argparse.ArgumentParser();p.add_argument('--php',default='php');p.add_argument('--count',type=int,default=256);p.add_argument('--repeats',type=int,default=2);p.add_argument('--output',type=pathlib.Path,required=True);p.add_argument('--quick',action='store_true');p.add_argument('--cpu-budget',type=int,choices=[2,4],required=True);p.add_argument('--jit',choices=['off','tracing'],required=True);p.add_argument('--timeout',type=int,default=180);a=p.parse_args()
assert a.count>=64 and a.count%2==0 and a.repeats>=1
cores=sorted(os.sched_getaffinity(0))[:a.cpu_budget]; assert len(cores)==a.cpu_budget
server_cores=cores; infra_cores=cores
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
            finally:
                writer.close()
                try:await writer.wait_closed()
                except (BrokenPipeError,ConnectionResetError) as e:errors.append(str(e))
        async def upstream():
            server=await asyncio.start_unix_server(handle,path=str(sock),backlog=2048);ready.set()
            async with server:
                while not stop.is_set():await asyncio.sleep(.005)
        thread=threading.Thread(target=lambda:asyncio.run(upstream()),daemon=True);thread.start()
        assert ready.wait(5),'upstream not ready'
        procs=[]; files=[]; errfiles=[]
        try:
            for i in range(processes):
                # Same total allowed CPU budget; one worker per selected core.
                count=a.count//processes+(i<a.count%processes)
                logfile=(a.output/f'{repeat}-{workload}-{processes}-{policy}-{worlds}-{i}.json').open('w+');files.append(logfile)
                errfile=(a.output/f'{repeat}-{workload}-{processes}-{policy}-{worlds}-{i}.stderr').open('w+');errfiles.append(errfile)
                proc=subprocess.Popen(['taskset','-c',str(server_cores[i%len(server_cores)]),a.php,'-d','opcache.enable_cli=1','-d','opcache.jit_buffer_size='+('64M' if a.jit=='tracing' else '0'),'-d','opcache.jit='+a.jit,str(src),str(sock),str(gate),str(i),str(count),policy,workload,str(worlds)],stdout=logfile,stderr=errfile,text=True)
                procs.append((proc,count))
            deadline=time.monotonic()+10
            while not all((root/f'go.{i}.ready').exists() for i in range(processes)):
                assert all(p.poll() is None for p,_ in procs) and time.monotonic()<deadline,'worker startup'
                time.sleep(.002)
            start=time.perf_counter();gate.touch();rss_peak=0;vms_peak=0;fd_peak=None;fd_complete_samples=0;fd_unavailable_samples=0;next_sample=start
            # Poll all processes; wall time includes every completed worker.
            while any(p.poll() is None for p,_ in procs):
                if time.perf_counter()-start>a.timeout:raise RuntimeError('trial timeout')
                now=time.perf_counter()
                if now>=next_sample:
                    rss=vms=fds=0;fd_complete=True
                    for proc,_ in procs:
                        if proc.poll() is not None:continue
                        try:
                            status=pathlib.Path(f'/proc/{proc.pid}/status').read_text()
                            for line in status.splitlines():
                                if line.startswith('VmRSS:'):rss+=int(line.split()[1])
                                elif line.startswith('VmSize:'):vms+=int(line.split()[1])
                        except (FileNotFoundError,ProcessLookupError,PermissionError):
                            fd_complete=False
                        try:
                            fds+=len(list(pathlib.Path(f'/proc/{proc.pid}/fd').iterdir()))
                        except (FileNotFoundError,ProcessLookupError,PermissionError):
                            # /proc may deny fd enumeration as a child exits.
                            # A partial total is not a valid capacity sample.
                            fd_complete=False
                    rss_peak=max(rss_peak,rss);vms_peak=max(vms_peak,vms)
                    if fd_complete:
                        fd_peak=fds if fd_peak is None else max(fd_peak,fds)
                        fd_complete_samples+=1
                    else:fd_unavailable_samples+=1
                    next_sample=now+.025
                time.sleep(.001)
            elapsed=time.perf_counter()-start
            rows=[]; seen=set();lat=[]
            for i,((proc,count),f) in enumerate(zip(procs,files)):
                errfiles[i].seek(0);stderr=errfiles[i].read()
                assert proc.returncode==0 and not stderr.strip(),(proc.returncode,stderr[-2000:])
                f.seek(0);row=json.load(f);assert row['count']==count and len(row['results'])==count
                assert row['peak_active']<=worlds and row['peak_cap']==worlds
                groups,per_group=map(int,policy.split('x'))
                assert row['groups']==groups and row['fibers_per_group']==per_group and len(row['group_peak'])==groups and max(row['group_peak'])<=per_group
                assert bool(row['jit'].get('on',False))==(a.jit=='tracing') and (a.jit!='tracing' or row['jit'].get('kind')==5)
                for n,res in enumerate(row['results']):
                    identity=f'{i}-{n}'; kind=kind_at(workload,n,count)
                    it={'io':0,'mixed':500,'cpu':3500}[kind]
                    assert res['id']==identity and identity not in seen and res['digest']==expected[it] and res['route']==route,res
                    seen.add(identity);lat.append(res['us'])
                row.pop('results');rows.append(row)
            want_io=sum(kind_at(workload,n,count)!='cpu' for _,count in procs for n in range(count))
            assert len(seen)==a.count and len(served)==want_io and len(set(served))==want_io and not errors,(len(served),want_io,errors)
            lat.sort()
            assert all(row['switches']==row['count']+sum(kind_at(workload,n,row['count'])!='cpu' for n in range(row['count'])) for row in rows)
            result=dict(cpu_budget=a.cpu_budget,jit=a.jit,groups=int(policy.split('x')[0]),fibers_per_group=int(policy.split('x')[1]),cpu_utilization_percent=100*sum(cpu(r['usage']) for r in rows)/(elapsed*a.cpu_budget),workload=workload,processes=processes,policy=policy,max_worlds=worlds,repeat=repeat,requests=a.count,rps=a.count/elapsed,p99_service_us=lat[min(len(lat)-1,int(.99*len(lat)))],cpu_seconds=sum(cpu(r['usage']) for r in rows),worker_peak_php_bytes=sum(r['peak_php_bytes'] for r in rows),io_completed=want_io,worker_rss_peak_kib=rss_peak,worker_vms_peak_kib=vms_peak,worker_fd_peak=fd_peak,fd_complete_samples=fd_complete_samples,fd_unavailable_samples=fd_unavailable_samples,p50_service_us=lat[len(lat)//2],workers=rows)
            print(json.dumps(result),flush=True);return result
        finally:
            for proc,_ in procs:
                if proc.poll() is None:proc.kill();proc.wait()
            for f in files+errfiles:f.close()
            stop.set();thread.join(5)
results=[];failures=[]
layouts=[(1,32),(4,8)] if a.quick else [(1,16),(1,32),(2,16),(4,8),(8,4),(1,64),(2,32),(4,16),(8,8),(1,128),(4,32),(8,16),(16,8)]
workers=(min(4,a.cpu_budget),) if a.quick else (2,4)
workloads=('io',) if a.quick else ('io','mixed','pulse')
try:
    for repeat in range(a.repeats):
        modes=[(n,f'{g}x{f}',g*f) for n in workers for g,f in layouts]
        if repeat%2:modes.reverse()
        for workload in workloads:
            for processes,policy,worlds in modes:
                try:results.append(trial(workload,processes,policy,worlds,repeat))
                except Exception as exc:
                    failure=dict(workload=workload,processes=processes,policy=policy,max_worlds=worlds,repeat=repeat,error=str(exc))
                    failures.append(failure);print('FAILED',json.dumps(failure),flush=True)
                finally:
                    (a.output/'summary.json').write_text(json.dumps(dict(scope='grouped value-only COW contexts; not independent HTTP/Zend state; same logical CPU budget including fixture upstream; sampled worker RSS/VMS/FD',server_cores=server_cores,infra_cores=infra_cores,php=subprocess.check_output([a.php,'-v'],text=True),results=results,failures=failures),indent=2))
                if len(failures)>=6:raise RuntimeError('too many failed capacity samples')
finally:
    print('CAPACITY_RESULTS',len(results),'FAILURES',len(failures),flush=True)
assert len(results)+len(failures)==len(modes)*len(workloads)*a.repeats
assert not failures
