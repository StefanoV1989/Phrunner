#!/usr/bin/env python3
"""Native ISEKAI frontend differential against stock WordPress HTTP bytes."""
import concurrent.futures,http.client,json,os,pathlib,re,signal,socket,statistics,subprocess as sp,sys,time
from service_metrics import snapshot,delta
from window_metrics import parse_windows
binary,php,app,reference,out=map(lambda x:pathlib.Path(x).resolve(),sys.argv[1:])
assert os.environ.get('GITHUB_ACTIONS')=='true'
out.mkdir(parents=True,exist_ok=True)
stock=json.loads(reference.read_text())
assert len(stock)==5 and stock['/']['status']==200 and stock['/?p=999999']['status']==404
here=pathlib.Path(__file__).resolve().parent
allowed=sorted(os.sched_getaffinity(0));assert len(allowed)>=4
cpus=','.join(map(str,allowed[:4]));client=','.join(map(str,allowed[4:8] or allowed[:4]))
ini=out/'php.ini'
ini.write_text('memory_limit=128M\nmax_execution_time=0\nmax_input_time=-1\nopcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\nopcache.file_update_protection=0\nopcache.memory_consumption=128\nopcache.jit=tracing\nopcache.jit_buffer_size=128M\nsession.auto_start=0\nvariables_order=GPCS\ndisplay_errors=0\nlog_errors=1\nrealpath_cache_size=0\n')
jit_mode=os.environ.get('WP_EARLY_JIT','tracing')
assert jit_mode in ('tracing','off','opcache-off')
if jit_mode in ('off','opcache-off'):
    ini.write_text(ini.read_text().replace('opcache.jit=tracing','opcache.jit=off').replace('opcache.jit_buffer_size=128M','opcache.jit_buffer_size=0'))
if jit_mode=='opcache-off':
    ini.write_text(ini.read_text().replace('opcache.enable=1','opcache.enable=0').replace('opcache.enable_cli=1','opcache.enable_cli=0'))
print('TENSEKAI_WP_EARLY_DIAGNOSTIC_JIT',jit_mode,flush=True)
env={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
env.update(PHP_INI_SCAN_DIR='',USE_ZEND_ALLOC='1',SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR='1',TENSEI_APP=str(app),TENSEI_BOOTSTRAP=str(here/'wordpress-early-bootstrap.php'),TENSEI_DISPATCH_SCRIPT=str(here/'wordpress-early-dispatch.php'),TENSEI_SCRIPT_SHUTDOWN='1',TENSEI_SCAN_VEC='128',TENSEI_MAP_COPY='block256')
def audit():
    rows=sp.check_output(['docker','exec','tensekai-wp-ci-db','mysql','-h127.0.0.1','-P13306','-uwordpress','-ptensekai-ci-fixture-only','wordpress','-N','-e','SELECT uri,COUNT(*) FROM tensekai_wp_shutdown GROUP BY uri'],text=True)
    return {uri:int(count) for uri,count in (line.split('\t') for line in rows.splitlines())}
def run(label,mode,owners,k,timed=False,order=0):
    dest=out/label;dest.mkdir(exist_ok=True)
    e=dict(env,TENSEI_RESET_MODE=mode,TENSEI_GATE_ONLY='0' if timed else '1')
    # Early boot admits many new declarations. Use the independently
    # validated native-table copy path, not the fixed-address prefix fast path.
    if mode.startswith('tracked'):e.update(TENSEI_TRACKED_EPOCH=str(k),TENSEI_NATIVE_COPY='block256')
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    def request(path,method='GET',headers=None,body=None):
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=25)
        try:
            conn.request(method,path,body=body,headers=headers or {})
            r=conn.getresponse()
            return dict(status=r.status,content_type=r.getheader('Content-Type'),location=r.getheader('Location'),body=r.read().decode('utf-8'),boot=r.getheader('X-Tensekai-Boot'),owner=r.getheader('X-Tensei-Owner'))
        finally:conn.close()
    from collections import Counter
    expected_audit=Counter()
    import threading
    audit_lock=threading.Lock()
    before_audit=audit()
    def compare(uri):
        row=request('/__sandbox/frontend'+uri[1:]);ref=stock[uri]
        for key in ('status','content_type','location','body'):
            assert row[key]==ref[key],(uri,key,str(row[key])[:600],str(ref[key])[:600])
        assert row['boot'] and row['owner'] is not None
        with audit_lock:expected_audit[uri]+=1
        return row
    log=dest/'server.log';samples=[]
    with log.open('w') as handle:
        p=sp.Popen(['taskset','-c',cpus,str(binary),str(port),str(ini),str(owners)],cwd=app,env=e,stdout=handle,stderr=sp.STDOUT)
        try:
            until=time.monotonic()+90
            while 'TENSEI_HTTP_READY' not in log.read_text():
                assert p.poll() is None and time.monotonic()<until,log.read_text()[-8000:]
                time.sleep(.05)
            cases=list(stock)
            for uri in cases:compare(uri)
            for method,uri,headers,body in [('POST','/probe',{},'x=1'),('GET','/probe?rest_route=/wp/v2/posts',{},None),('GET','/probe',{'Cookie':'x=1'},None),('GET','/probe',{'Authorization':'Bearer fixture'},None),('GET','/probe',{'X-WP-Nonce':'fixture'},None)]:
                assert request(uri,method,headers,body)['status']==501,(method,uri)
            counts={str(i):0 for i in range(owners)};boots={};fresh=set()
            minimum=max(32,3*k+2) if not timed else 32
            for batch in range(12*owners+8):
                if min(counts.values())>=minimum:break
                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                    rows=list(pool.map(compare,[cases[i%len(cases)] for i in range(max(32,minimum))]))
                for row in rows:
                    owner=row['owner'];counts[owner]+=1
                    if mode=='disposable':
                        assert row['boot'] not in fresh;fresh.add(row['boot'])
                    else:assert boots.setdefault(owner,row['boot'])==row['boot']
            assert min(counts.values())>=minimum,counts
            if mode!='disposable':assert len(set(boots.values()))==owners
            print('TENSEKAI_WP_EARLY_FRONTEND_GATE_OK',label,counts,flush=True)
            if timed:
                # Fixed completed-request counts: verify every byte AND every
                # shutdown insert. No timed-client cancellation ambiguity.
                for c in ((1,64) if order==0 else (64,1)):
                    for n,measure in ((max(64,c*2),False),(1024 if c==1 else 2048,True)):
                        latencies=[]
                        def task(_):
                            t=time.perf_counter_ns()
                            compare('/')
                            return (time.perf_counter_ns()-t)/1e6
                        with concurrent.futures.ThreadPoolExecutor(max_workers=c) as pool:
                            before=snapshot(p.pid) if measure else None
                            start=time.perf_counter_ns()
                            latencies=list(pool.map(task,range(n)))
                            d=http.client.HTTPConnection('127.0.0.1',port,timeout=35)
                            try:
                                d.request('GET','/__tensei_drain');r=d.getresponse()
                                assert r.status==200 and r.read()==b'drained'
                            finally:d.close()
                            elapsed=(time.perf_counter_ns()-start)/1e9
                            if measure:
                                sample=dict(concurrency=c,rps=n/elapsed,p99_ms=sorted(latencies)[(99*n+99)//100-1],requests=n)
                                sample.update(delta(before,snapshot(p.pid),n))
                                samples.append(sample)
                for uri in cases:compare(uri)
        finally:
            if p.poll() is None:p.send_signal(signal.SIGTERM)
            try:p.wait(timeout=40)
            except sp.TimeoutExpired:p.kill();p.wait();raise
            finally:print(log.read_text()[-10000:],flush=True)
            assert p.returncode==0,p.returncode
    after_audit=audit()
    expected_total=Counter(before_audit)+expected_audit
    assert after_audit==dict(expected_total),('shutdown audit mismatch',label,dict(expected_total),after_audit)
    print('TENSEKAI_WP_EXACT_ONCE_SHUTDOWN_OK',label,sum(expected_audit.values()),flush=True)
    text=log.read_text()
    assert text.count('TENSEI_HTTP_OWNER_DRAINED')==owners and f'TENSEI_HTTP_DRAINED owners={owners}' in text
    if mode.startswith('tracked'):
        metrics=parse_windows(text,owners,adaptive=False)
        assert text.count('TENSEI_EPOCH_SELFTEST_OK')==owners
        if not timed:
            for owner in range(owners):
                assert sum(x['rearmed'] for x in metrics['phase'] if x['owner']==owner)>=3
    (dest/'samples.json').write_text(json.dumps(samples,indent=2))
    return samples
assert jit_mode=='tracing'
run('gate-fresh','disposable',1,0)
for k in (1,128):
    for owners in (1,4):run(f'gate-k{k}-{owners}','tracked-verified',owners,k)
raw=[]
for block in range(4):
    pair={}
    for arm in (('fresh','early') if block%2==0 else ('early','fresh')):
        pair[arm]=run(f'pair-{block}-{arm}','disposable' if arm=='fresh' else 'tracked',4,0 if arm=='fresh' else 128,True,block%2)
    raw.append(pair)
    (out/'raw.json').write_text(json.dumps(raw,indent=2))
summary={}
for c in (1,64):
    pairs=[(next(x for x in b['early'] if x['concurrency']==c),next(x for x in b['fresh'] if x['concurrency']==c)) for b in raw]
    summary[str(c)]={m:dict(early=statistics.median(a[m] for a,b in pairs),fresh=statistics.median(b[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
print('TENSEKAI_WP_EARLY_PERF_RESULT',json.dumps(summary),flush=True)
(out/'summary.json').write_text(json.dumps(summary,indent=2))
