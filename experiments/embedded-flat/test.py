#!/usr/bin/env python3
"""Actual embedded Saker HTTP; grouped request-local COW fixture, not transparent Zend isolation."""
import concurrent.futures as cf, hashlib, http.client, json, os, pathlib, shutil, signal, subprocess, tempfile, threading, time, argparse
ROOT=pathlib.Path(__file__).resolve().parents[2];HERE=pathlib.Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--cpu',type=int,choices=(2,4),required=True);a=p.parse_args()
cores=sorted(os.sched_getaffinity(0))[:a.cpu];assert len(cores)==a.cpu
os.sched_setaffinity(0,cores)
OUT=ROOT/'embedded-flat-results'/str(a.cpu);OUT.mkdir(parents=True,exist_ok=True)
def digest(n):
    s='saker'
    for _ in range(n):s=hashlib.sha256(s.encode()).hexdigest()
    return s
digests={k:digest(n) for k,n in [('io',0),('mixed',500),('cpu',3500)]}
def snapshot(pid):
    fields={}
    for line in pathlib.Path(f'/proc/{pid}/status').read_text().splitlines():
        if line.startswith(('VmRSS:','VmSize:','VmHWM:')):fields[line.split(':')[0]]=int(line.split()[1])
    stat=pathlib.Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
    fields['cpu_s']=(int(stat[11])+int(stat[12]))/os.sysconf('SC_CLK_TCK')
    try:fields['fd']=len(list(pathlib.Path(f'/proc/{pid}/fd').iterdir()))
    except OSError:fields['fd']=None
    try:
        for line in pathlib.Path(f'/proc/{pid}/smaps_rollup').read_text().splitlines():
            if line.startswith('Pss:'):fields['Pss']=int(line.split()[1])
    except OSError:pass
    return fields
rows=[]
with tempfile.TemporaryDirectory() as td:
    base=pathlib.Path(td);app=base/'app';(app/'public').mkdir(parents=True)
    for src,dst in [(HERE/'index.php',app/'public/index.php'),(HERE/'GroupedScope.php',app/'GroupedScope.php'),(HERE/'FlatScope.php',app/'FlatScope.php'),(ROOT/'compat/phrunner.php',app/'compat.php')]:shutil.copy(src,dst)
    (app/'.phrunner-generation').write_text('one')
    with (OUT/'upstream.log').open('w') as log:
        upstream=subprocess.Popen(['python3','-u',str(HERE/'server.py')],stdout=subprocess.PIPE,stderr=log,text=True)
        try:
            port=int(upstream.stdout.readline())
            # Same process affinity covers server, upstream and load generator.
            for threads in (4,):
                for tracing in (True,):
                    name=f'{threads}-warm-'+('tracing' if tracing else 'off')
                    ini=base/(name+'.ini');ini.write_text((ROOT/'php.ini').read_text().replace('opcache.jit=disable','opcache.jit=tracing\nopcache.jit_buffer_size=128M' if tracing else 'opcache.jit=disable\nopcache.jit_buffer_size=0'))
                    cfg=base/(name+'.toml')
                    cfg.write_text(f'[server]\nlisten="127.0.0.1:18197"\nphp_threads={threads}\nmax_inflight=128\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ini))}\npersistent=true\n')
                    env=dict(os.environ,SAKER_FIBER_FIXTURE_PORT=str(port));env.pop('PHRUNNER_EXPERIMENTAL_PERSISTENT_BOOTSTRAP',None)
                    with (OUT/(name+'.log')).open('w') as log2:
                        proc=subprocess.Popen([str(ROOT/'target/release/phrunner'),'--config',str(cfg)],cwd=ROOT,env=env,stdout=log2,stderr=subprocess.STDOUT)
                        def request(token,work,width,groups,n=64,layout='grouped'):
                            body=('body-'+token).encode();auth='Bearer '+token;sha=hashlib.sha256(body).hexdigest()
                            c=http.client.HTTPConnection('127.0.0.1',18197,timeout=40);start=time.monotonic()
                            try:
                                c.request('POST',f'/?id={token}&work={work}&n={n}&width={width}&groups={groups}&layout={layout}',body=body,headers={'Authorization':auth,'Cookie':'identity='+token,'Content-Type':'application/octet-stream'})
                                r=c.getresponse();data=r.read();assert r.status==200,(name,r.status,data[:100])
                                v=json.loads(data)
                                assert v['id']==token and v['auth']==auth and v['cookie']==token and v['body_hash']==sha
                                assert v['results']==[[token+'-'+str(k),digests[work],sha] for k in range(n)]
                                assert v['zts'] and v['sapi']=='phrunner' and r.getheader('X-Fixture-Identity')==token
                                assert bool(v['jit']['on'])==tracing and (not tracing or v['jit']['kind']==5),v['jit']
                                assert 1<=v['peak']<=width and len(v['group_peak'])==groups and max(v['group_peak'])<=width//groups
                                assert v['layout']==layout
                                assert (v['switches']==0 and v['peak']==1) if layout=='direct' else (v['switches']>=n and (work=='cpu' or v['switches']>=2*n))
                                return time.monotonic()-start,v['boot'],v['peak'],v['switches']
                            finally:c.close()
                        try:
                            for _ in range(100):
                                assert proc.poll() is None,(name,proc.returncode)
                                try:request('ready','io',4,1,4);break
                                except OSError:time.sleep(.1)
                            else:raise RuntimeError('not ready')
                            # One serial control for each I/O work type, then matched-width layouts.
                            # C100 samples use >=100 requests; three repeats and reverse order.
                            layouts=[('flat',1,32),('lazy',1,32),('grouped',1,32),('grouped',4,8),('flat',1,64),('lazy',1,64),('grouped',1,64),('grouped',4,16)]
                            for repeat in range(3):
                                cases=[(work,layout,g,f,c) for work in ('io','mixed') for layout,g,f in layouts for c in (16,100)]
                                cases += [('cpu',layout,g,f,100) for layout,g,f in layouts if g*f==32]
                                cases += [('cpu','direct',1,32,100)]
                                if repeat%2:cases.reverse()
                                for work,layout,g,f,concurrency in cases:
                                    width=g*f;count=128
                                    # 32 warmup requests for the same layout before timing.
                                    with cf.ThreadPoolExecutor(max_workers=16) as pool:
                                        list(pool.map(lambda i:request(f'w-{repeat}-{layout}-{work}-{g}-{f}-{concurrency}-{i}',work,width,g,layout=layout),range(16)))
                                    before=snapshot(proc.pid);samples=[];stop=threading.Event()
                                    def sample():
                                        while not stop.is_set():
                                            try:samples.append(snapshot(proc.pid))
                                            except (OSError,ValueError):pass
                                            stop.wait(.1)
                                    monitor=threading.Thread(target=sample,daemon=True);monitor.start()
                                    start=time.monotonic()
                                    try:
                                        with cf.ThreadPoolExecutor(max_workers=concurrency) as pool:
                                            values=list(pool.map(lambda i:request(f'r-{repeat}-{layout}-{work}-{g}-{f}-{concurrency}-{i}',work,width,g,layout=layout),range(count)))
                                        wall=time.monotonic()-start
                                    finally:stop.set();monitor.join(2)
                                    after=snapshot(proc.pid);samples.extend([before,after])
                                    latency=sorted(v[0]*1000 for v in values);cpu=after['cpu_s']-before['cpu_s']
                                    def peak(key):
                                        vals=[s[key] for s in samples if s.get(key) is not None];return max(vals) if vals else None
                                    row=dict(layout=layout,cpu_budget=a.cpu,threads=threads,jit=tracing,work=work,groups=g,fibers_per_world=f,width=width,concurrency=concurrency,repeat=repeat,requests=count,tasks=count*64,rps=count/wall,ops_per_s=count*64/wall,p50_ms=latency[len(latency)//2],p99_ms=latency[min(len(latency)-1,int(.99*len(latency)))],cpu_seconds=cpu,cpu_percent=100*cpu/(wall*a.cpu),rss_kib=peak('VmRSS'),pss_kib=peak('Pss'),vms_kib=peak('VmSize'),fd_peak=peak('fd'),boot_count=len(set(v[1] for v in values)),observed_peak=max(v[2] for v in values),switches=sum(v[3] for v in values))
                                    assert row['boot_count']<=threads,(name,row)
                                    rows.append(row);print(json.dumps(row),flush=True);(OUT/'summary.json').write_text(json.dumps(rows,indent=2))
                        finally:
                            if proc.poll() is None:proc.send_signal(signal.SIGINT)
                            try:proc.wait(timeout=20)
                            except subprocess.TimeoutExpired:proc.kill();proc.wait();raise
                        assert proc.returncode==0,(name,proc.returncode)
        finally:upstream.terminate();upstream.wait(timeout=5)
print('SAKER_EMBEDDED_FLAT_COW_OK',len(rows),flush=True)
