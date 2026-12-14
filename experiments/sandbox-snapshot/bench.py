#!/usr/bin/env python3
"""Controlled PHP CLI process-world probe. Not an HTTP or production-runtime benchmark."""
import argparse, concurrent.futures, hashlib, json, os, pathlib, secrets, signal, socket, statistics, subprocess, tempfile, threading, time
P=argparse.ArgumentParser(); P.add_argument('--php',default='php'); P.add_argument('--requests',type=int,default=600); P.add_argument('--slots',type=int,default=4); P.add_argument('--concurrency',type=int,default=8); P.add_argument('--output',type=pathlib.Path,required=True); P.add_argument('--repeats',type=int,default=2); a=P.parse_args()
assert 1<=a.slots<=32 and a.requests>=a.concurrency>=1 and a.repeats>=1
MODES=['fresh','warm-reset','snapshot-sync','snapshot-async','fresh-async']; EXPECTED=hashlib.sha256(b'fixture-17').hexdigest(); SRC=pathlib.Path(__file__).resolve().with_name('world.php')
cores=sorted(os.sched_getaffinity(0)); server_cores=cores[:min(2,len(cores))]; driver_cores=cores[2:] or cores
version=subprocess.check_output([a.php,'-v'],text=True); a.output.mkdir(parents=True,exist_ok=True)
def sample_mem(pid):
    try: pids=[pid]+[int(p) for p in pathlib.Path(f'/proc/{pid}/task/{pid}/children').read_text().split()]
    except OSError:return 0
    total=0
    for p in pids:
        try:
            for line in pathlib.Path(f'/proc/{p}/smaps_rollup').read_text().splitlines():
                if line.startswith('Pss:'):total+=int(line.split()[1]); break
        except (OSError, ProcessLookupError):pass
    return total
def request(path):
    id=secrets.token_hex(12); t=time.perf_counter_ns()
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(20); s.connect(str(path)); s.sendall((id+'\n').encode())
        with s.makefile('rb') as f: result=json.loads(f.readline(512))
    assert result=={'id':id,'clean':True,'value':EXPECTED},result
    return (time.perf_counter_ns()-t)/1000
def cpu(usage):
    return sum(usage.get('ru_'+kind+'.tv_sec',0)+usage.get('ru_'+kind+'.tv_usec',0)/1e6 for kind in ['utime','stime'])
def trial(mode,repeat):
    with tempfile.TemporaryDirectory(prefix='saker-w-') as d:
        path=pathlib.Path(d); logfile=a.output/f'{repeat}-{mode}.log'
        with logfile.open('w') as log:
            proc=subprocess.Popen(['taskset','-c',','.join(map(str,server_cores)),a.php,'-d','opcache.enable_cli=0',str(SRC),d,mode,str(a.slots),str(a.slots)],stdout=log,stderr=log,start_new_session=True)
            stop=threading.Event(); peak=[0]
            def sampler():
                while not stop.wait(.05):peak[0]=max(peak[0],sample_mem(proc.pid))
            sampler_thread=threading.Thread(target=sampler,daemon=True); sampler_thread.start()
            try:
                deadline=time.monotonic()+15
                while not (path/'ready').exists():
                    assert proc.poll() is None and time.monotonic()<deadline,'readiness failed'
                    time.sleep(.01)
                with concurrent.futures.ThreadPoolExecutor(max_workers=a.concurrency) as pool:
                    list(pool.map(lambda _:request(path/'world.sock'),range(a.concurrency*2)))
                    start=time.perf_counter(); lat=list(pool.map(lambda _:request(path/'world.sock'),range(a.requests))); elapsed=time.perf_counter()-start
                drain_start=time.perf_counter(); proc.send_signal(signal.SIGTERM); assert proc.wait(timeout=15)==0,'drain failure'; drain=time.perf_counter()-drain_start
                stats=json.loads((path/'stats.json').read_text()); total=a.requests+a.concurrency*2
                assert stats['accepted']==stats['responded']==stats['cleaned']==total and stats['failed']==0,stats
                assert stats['peak_children']<=a.slots*(2 if mode.endswith('-async') else 1),stats
                lat.sort(); row=dict(mode=mode,repeat=repeat,requests=a.requests,rps=a.requests/elapsed,p50_us=statistics.median(lat),p99_us=lat[min(len(lat)-1,int(len(lat)*.99))],drain_seconds=drain,peak_pss_kib=peak[0] or None,cpu_seconds_including_warmup_and_drain=cpu(stats['self_usage'])+cpu(stats['child_usage']),stats=stats)
                print(json.dumps(row),flush=True); return row
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid,signal.SIGKILL); proc.wait()
                stop.set(); sampler_thread.join()
results=[]
try:
    os.sched_setaffinity(0,driver_cores)
    for repeat in range(a.repeats):
        for mode in (MODES if repeat%2==0 else list(reversed(MODES))):results.append(trial(mode,repeat))
finally:
    (a.output/'results.json').write_text(json.dumps(dict(scope='PHP CLI local IPC only; not Saker/Zend integration or Cairo comparison',php=version,server_cpus=server_cores,driver_cpus=driver_cores,slots=a.slots,concurrency=a.concurrency,results=results),indent=2))
assert len(results)==len(MODES)*a.repeats
