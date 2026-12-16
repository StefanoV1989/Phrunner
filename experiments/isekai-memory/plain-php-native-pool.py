#!/usr/bin/env python3
"""Plain PHP facade screen: stock HTTP parity, verified rollback, matched fresh/ISEKAI."""
import concurrent.futures as cf,http.client,json,os,pathlib,re,signal,socket,statistics,subprocess as sp,sys,time,uuid
from service_metrics import snapshot,delta
from window_metrics import parse_windows
binary,php,out=map(lambda p:pathlib.Path(p).resolve(),sys.argv[1:])
assert os.environ.get('GITHUB_ACTIONS')=='true'
driver=os.environ['PLAIN_DB'];assert driver in ('mysql','pgsql')
here=pathlib.Path(__file__).resolve().parent
out.mkdir(parents=True,exist_ok=True)
allowed=sorted(os.sched_getaffinity(0));assert len(allowed)>=4
cpus=','.join(map(str,allowed[:4]));client=','.join(map(str,allowed[4:8] or allowed[:4]))
ini=out/'php.ini'
ini.write_text('memory_limit=128M\nprecision=14\nmax_execution_time=0\nmax_input_time=-1\nopcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\nopcache.file_update_protection=0\nopcache.memory_consumption=128\nopcache.jit=tracing\nopcache.jit_buffer_size=128M\nsession.auto_start=0\nvariables_order=GPCS\ndisplay_errors=0\nlog_errors=1\nrealpath_cache_size=0\n')
env={k:v for k,v in os.environ.items() if not k.startswith(('TENSEI_','PHRUNNER_NATIVE_','PHRUNNER_PROXY_','TENSEKAI_RUNTIME_','PLAIN_STOCK'))}
env.update(PHP_INI_SCAN_DIR='',USE_ZEND_ALLOC='1',SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR='1',TENSEI_BOOTSTRAP=str(here/'plain-php.php'),TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC='128',TENSEI_MAP_COPY='block256',TENSEI_MM_SPLIT='0',TENSEI_MM_EXACT='0',TENSEI_MM_CENSUS='0')
def user(i):return dict(id=i,name=f'user{i:05d}',email=f'user{i:05d}@example.test')
cases={'/probe':dict(identity=None,scope=None,cookie=None,header=None,boot=None,autoload=None),'/__sandbox/symfony':dict(identity=None,header=None,cookie=None,boot=None,autoload=None),'/__sandbox/user?id=123':user(123),'/__sandbox/search?search=user01':dict(users=[user(i) for i in range(1000,1010)])}
def compact(v):return json.dumps(v,separators=(',',':'),ensure_ascii=False)
def db_diagnostics(label,pid):
    if driver!='mysql':return
    # Test-only status counters; no queries containing user data or credentials.
    print('TENSEKAI_PLAIN_DB_DIAGNOSTICS',label,flush=True)
    sql="SHOW GLOBAL STATUS WHERE Variable_name IN ('Aborted_connects','Aborted_clients','Connections','Threads_connected','Threads_running','Max_used_connections','Connection_errors_accept','Connection_errors_internal','Connection_errors_max_connections','Connection_errors_peer_address','Connection_errors_select','Connection_errors_tcpwrap');"
    try:
        d=sp.run(['docker','exec','tensekai-plain-db','mysql','-utensekai','-ptensekai-ci-only','tensekai','-N','-e',sql],text=True,capture_output=True,timeout=8)
        print(d.stdout,flush=True)
        print('DB status exit',d.returncode,flush=True)
        print('TCP summary',sp.check_output(['ss','-s'],text=True,timeout=5),flush=True)
        print('service_fds',len(list(pathlib.Path(f'/proc/{pid}/fd').iterdir())),flush=True)
    except (OSError,sp.SubprocessError) as exc:print('diagnostics unavailable',type(exc).__name__,flush=True)
def run(label,mode,owners,k,timed=False,order=0,native=False):
    dest=out/label;dest.mkdir(exist_ok=True)
    e=dict(env,TENSEI_RESET_MODE=mode,TENSEI_GATE_ONLY='0' if timed else '1')
    if native:
        e.update(PHRUNNER_NATIVE_MYSQL='1',PHRUNNER_NATIVE_BATCH_RESET='1',PHRUNNER_NATIVE_PHYSICAL='1',PHRUNNER_NATIVE_MYSQL_POLL_READ='1',PHRUNNER_PROXY_UPSTREAM='127.0.0.1:13306',PHRUNNER_PROXY_USER='tensekai',PHRUNNER_PROXY_DB='tensekai',PHRUNNER_PROXY_PASSWORD='tensekai-ci-only',PHRUNNER_PROXY_UPSTREAM_PASSWORD='tensekai-ci-only',PHRUNNER_PROXY_MAX='8')
    if mode.startswith('tracked'):e['TENSEI_TRACKED_EPOCH']=str(k)
    else:e.pop('TENSEI_NATIVE_PREFIX',None)
    if mode=='stock':e['PLAIN_STOCK']='1'
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    args=[str(php),'-c',str(ini),'-S',f'127.0.0.1:{port}',str(here/'plain-php.php')] if mode=='stock' else [str(binary),str(port),str(ini),str(owners)]
    log=dest/'server.log';samples=[]
    def call(path,method='GET',payload=None,headers=None,status=200):
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=25)
        try:
            h=dict(headers or {})
            body=None
            if payload is not None:h['Content-Type']='application/json';body=compact(payload)
            conn.request(method,path,body=body,headers=h)
            r=conn.getresponse();raw=r.read()
            assert r.status==status,(path,r.status,raw[:400])
            assert r.getheader('Content-Type')=='application/json',(path,r.getheaders())
            return json.loads(raw),r.getheader('X-Tensei-Owner'),raw.decode()
        finally:conn.close()
    def check(path):
        row,owner,raw=call(path);assert row==cases[path] and raw==compact(cases[path]),(path,row)
        return owner
    def count():return call('/__sandbox/count')[0]
    def write(rollback=False):
        row,_,_=call('/__sandbox/crud','POST',dict(token=uuid.uuid4().hex,rollback=rollback))
        assert row==dict(ok=True,rolled_back=rollback),row
    def canary(i):
        dirty=i%2==0;marker=f'{label}-{i}';identity=f'user-{i%3}' if dirty else None
        headers={'X-Fixture-Identity':identity,'Cookie':'fixture='+marker} if identity else {}
        row,owner,_=call('/__sandbox/canary'+('?dirty='+marker if dirty else ''),headers=headers)
        assert all(row[x] is None for x in ('previous','static','local','global')) and row['precision']=='14',row
        assert row['identity']==identity and row['cookie']==('fixture='+marker if dirty else None),row
        return row['boot'],owner
    def drain():
        if mode=='stock':return
        d=http.client.HTTPConnection('127.0.0.1',port,timeout=35)
        try:
            d.request('GET','/__tensei_drain');r=d.getresponse();assert r.status==200 and r.read()==b'drained'
        finally:d.close()
    with log.open('w') as handle:
        p=sp.Popen(['taskset','-c',cpus]+args,cwd=here,env=e,stdout=handle,stderr=sp.STDOUT)
        try:
            until=time.monotonic()+90
            ready='Development Server' if mode=='stock' else 'TENSEI_HTTP_READY'
            while ready not in log.read_text():
                assert p.poll() is None and time.monotonic()<until,log.read_text()[-8000:]
                time.sleep(.05)
            for path in cases:check(path)
            assert call('/__sandbox/user?id=999999',status=404)[0]=={'error':'not found'}
            assert call('/__sandbox/crud','POST',{},status=400)[0]=={'error':'invalid token'}
            for i in range(32):
                assert call('/__sandbox/db-isolation'+('?dirty=1' if i%2==0 else ''))[0]==dict(previous=None,temporary_table=False)
            before=count();assert before['writes']==0
            with cf.ThreadPoolExecutor(max_workers=8 if mode!='stock' else 1) as pool:
                list(pool.map(lambda i:write(i%2==0),range(32)))
            assert count()==dict(writes=0,audit=before['audit']+16)
            minimum=max(32,3*k+2) if not timed else 32
            counts={str(i):0 for i in range(owners)} if mode!='stock' else {None:0}
            boots={};fresh=set()
            for batch in range(12*owners+8):
                if min(counts.values())>=minimum:break
                with cf.ThreadPoolExecutor(max_workers=8 if mode!='stock' else 1) as pool:
                    rows=list(pool.map(canary,range(batch*minimum,(batch+1)*minimum)))
                for boot,owner in rows:
                    counts[owner]+=1
                    if mode in ('stock','disposable'):
                        assert boot not in fresh;fresh.add(boot)
                    else:assert boots.setdefault(owner,boot)==boot
            assert min(counts.values())>=minimum,counts
            if mode not in ('stock','disposable'):assert len(set(boots.values()))==owners
            if mode!='stock':
                with cf.ThreadPoolExecutor(max_workers=8) as pool:
                    jits=list(pool.map(lambda _:call('/__jit'),range(64)))
                assert {owner for _,owner,_ in jits}==set(counts)
                assert all(row['opcache'] and row['jit']['on'] and row['jit']['kind']==5 for row,_,_ in jits)
            print('TENSEKAI_PLAIN_GATE_OK',driver,label,counts,flush=True)
            if timed:
                lua=here.parents[1]/'benchmark-preflight/scripts/wrk.lua'
                for c in ((1,64) if order==0 else (64,1)):
                    paths=list(cases.items())
                    if order:paths.reverse()
                    for path,expected in paths:
                        db_diagnostics(f'{label} c={c} {path} before',p.pid)
                        for seconds,measure in ((2,False),(8,True)):
                            before=snapshot(p.pid) if measure else None
                            raw=sp.check_output(['taskset','-c',client,'wrk','-t'+str(min(c,4)),'-c'+str(c),'-d'+str(seconds)+'s','--timeout','15s','--latency','-s',str(lua),f'http://127.0.0.1:{port}'+path,'--','GET',compact(expected)],text=True,timeout=seconds+40)
                            m=re.search(r'BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)',raw)
                            assert m and 'Socket errors:' not in raw and 'Non-2xx or 3xx responses:' not in raw,raw
                            n,checked,bad,elapsed,p50,p95,p99=map(int,m.groups());assert n==checked and n>0 and bad==0 and elapsed>0
                            drain()
                            if measure:
                                s=dict(workload=path,concurrency=c,rps=n*1e6/elapsed,p99_ms=p99/1000,requests=n)
                                s.update(delta(before,snapshot(p.pid),n));samples.append(s)
                                (dest/f'wrk-{len(samples)}.txt').write_text(raw)
                    # Fixed-count unique write tokens, exact external effect audit.
                    db_diagnostics(f'{label} c={c} crud before',p.pid)
                    n=256 if c==1 else 512
                    before_count=count();before=snapshot(p.pid);start=time.perf_counter_ns()
                    def timed_write(_):
                        t=time.perf_counter_ns();write();return (time.perf_counter_ns()-t)/1e6
                    with cf.ThreadPoolExecutor(max_workers=c) as pool:lat=list(pool.map(timed_write,range(n)))
                    drain();elapsed=(time.perf_counter_ns()-start)/1e9;after=snapshot(p.pid)
                    assert count()==dict(writes=0,audit=before_count['audit']+n)
                    s=dict(workload='transactional-crud',concurrency=c,rps=n/elapsed,p99_ms=sorted(lat)[(99*n+99)//100-1],requests=n)
                    s.update(delta(before,after,n));samples.append(s)
                for path in cases:check(path)
                canary(100000);canary(100001)
                for i in range(16):assert call('/__sandbox/db-isolation'+('?dirty=1' if i%2==0 else ''))[0]==dict(previous=None,temporary_table=False)
        finally:
            db_diagnostics(f'{label} end',p.pid)
            if p.poll() is None:p.send_signal(signal.SIGTERM)
            try:p.wait(timeout=40)
            except sp.TimeoutExpired:p.kill();p.wait();raise
            finally:print(log.read_text()[-7000:],flush=True)
            assert p.returncode==0 or (mode=='stock' and p.returncode==-signal.SIGTERM),p.returncode
    text=log.read_text()
    if mode!='stock':assert text.count('TENSEI_HTTP_OWNER_DRAINED')==owners and f'TENSEI_HTTP_DRAINED owners={owners}' in text
    if mode.startswith('tracked'):
        assert text.count('TENSEI_EPOCH_SELFTEST_OK')==owners
        metrics=parse_windows(text,owners,adaptive=False)
        if not timed:
            for owner in range(owners):assert sum(x['rearmed'] for x in metrics['phase'] if x['owner']==owner)>=3
    if native:
        stats=re.findall(r'MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=(true|false)',text)
        assert len(stats)==1,stats
        created,reused,reset,discarded=map(int,stats[0][:4])
        assert created>=8 and reused>0 and reset>0 and discarded==0 and stats[0][4]=='true',stats
        assert re.search(r'MYSQL_NATIVE_DIRECT_AUTH authenticated=[1-9]\d*',text)
        assert re.search(r'MYSQL_NATIVE_PHYSICAL leases=[1-9]\d*',text)
        print('TENSEKAI_PLAIN_POOL_GATE_OK',label,stats,flush=True)
    (dest/'samples.json').write_text(json.dumps(samples,indent=2));return samples
assert driver=='mysql'
run('stock','stock',1,0)
for native in (False,True):
    for k in (1,128):
        for owners in (1,4):run(f'gate-{native}-{k}-{owners}','tracked-verified',owners,k,native=native)
raw=[]
for block in range(3):
    pair={}
    for arm in (('direct','native') if block%2==0 else ('native','direct')):
        pair[arm]=run(f'pair-{block}-{arm}','tracked',4,128,True,block%2,native=(arm=='native'))
    raw.append(pair);(out/'raw.json').write_text(json.dumps(raw,indent=2))
summary={}
for path in [*cases,'transactional-crud']:
    summary[path]={}
    for c in (1,64):
        pairs=[(next(x for x in b['native'] if x['concurrency']==c and x['workload']==path),next(x for x in b['direct'] if x['concurrency']==c and x['workload']==path)) for b in raw]
        summary[path][str(c)]={m:dict(native=statistics.median(a[m] for a,b in pairs),direct=statistics.median(b[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
print('TENSEKAI_PLAIN_POOL_RESULT',driver,json.dumps(summary),flush=True)
(out/'summary.json').write_text(json.dumps(summary,indent=2))
