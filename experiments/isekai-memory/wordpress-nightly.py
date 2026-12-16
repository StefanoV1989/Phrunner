#!/usr/bin/env python3
"""Strict WordPress query/lifecycle feasibility screen, not full HTTP compatibility."""
import concurrent.futures,http.client,json,os,pathlib,re,signal,socket,statistics,subprocess as sp,sys,time
from service_metrics import snapshot,delta
from window_metrics import parse_windows
binary,php,app,out=map(lambda p:pathlib.Path(p).resolve(),sys.argv[1:])
assert os.environ.get('GITHUB_ACTIONS')=='true'
out.mkdir(parents=True,exist_ok=True)
cookies=json.loads((app.parent/'wp-fixture-cookies.json').read_text())
titles=[f'TensekaiFixture {i}' for i in range(3)]
expected=json.dumps(dict(titles=titles,user=0),separators=(',',':'))
here=pathlib.Path(__file__).resolve().parent
allowed=sorted(os.sched_getaffinity(0));assert len(allowed)>=4
cpus=','.join(map(str,allowed[:4]));client=','.join(map(str,allowed[4:8] or allowed[:4]))
ini=out/'php.ini'
ini.write_text('memory_limit=128M\nmax_execution_time=0\nmax_input_time=-1\nopcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\nopcache.file_update_protection=0\nopcache.memory_consumption=128\nopcache.jit=tracing\nopcache.jit_buffer_size=128M\nsession.auto_start=0\nvariables_order=GPCS\ndisplay_errors=0\nlog_errors=1\nrealpath_cache_size=0\n')
env={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
env.update(PHP_INI_SCAN_DIR='',USE_ZEND_ALLOC='1',SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR='1',TENSEI_APP=str(app),TENSEI_BOOTSTRAP=str(here/'wordpress.php'),TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC='128',TENSEI_MAP_COPY='block256',TENSEI_MM_SPLIT='0',TENSEI_MM_EXACT='0',TENSEI_MM_CENSUS='0')
# Distinguish fixture/lifecycle authentication failure from native restoration.
# Each test starts an independent PHP CLI process; no cookie on the command line.
preflight="""require getenv('TENSEI_BOOTSTRAP');
$rows=json_decode(file_get_contents(dirname(getenv('TENSEI_APP')).'/wp-fixture-cookies.json'),true,512,JSON_THROW_ON_ERROR);
$i=(int)getenv('WP_FIXTURE_IDENTITY');
$headers=$i<0?[]:[['Cookie',$rows[$i]['cookie']]];
[$status,$h,$body]=tensei_http_dispatch('GET','/__sandbox/canary','',$headers);
$r=json_decode($body,true,512,JSON_THROW_ON_ERROR);
if($status!==200||$r['user']!==($i<0?0:$rows[$i]['id'])||$r['edit']!==($i===0))throw new RuntimeException('Resident lifecycle PHP-only authentication failed: index='.$i.' uid='.$r['user']);
echo 'WP_RESIDENT_PHP_AUTH_OK '.$i."\\n";"""
for identity in (0,1,-1):
    sp.run([str(php),'-c',str(ini),'-r',preflight],cwd=app,env=dict(env,WP_FIXTURE_IDENTITY=str(identity)),check=True,timeout=90)
def run(label,mode,owners,k,timed=False,order=0,profile=False,freshness=False):
    dest=out/label;dest.mkdir(exist_ok=True)
    e=dict(env,TENSEI_RESET_MODE=mode,TENSEI_GATE_ONLY='0' if timed else '1')
    if profile:
        e.update(TENSEI_DETAIL='1',TENSEI_BOOTSTRAP=str(here/'wordpress-db-profile.php'))
    if mode.startswith('tracked'):
        e['TENSEI_TRACKED_EPOCH']=str(k)
    else:
        # Prefix/epoch tracking are not valid in fresh disposable mode.
        e.pop('TENSEI_NATIVE_PREFIX',None)
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    log=dest/'server.log'
    def call(path,cookie=None):
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=20)
        try:
            conn.request('GET',path,headers={'Cookie':cookie} if cookie else {})
            r=conn.getresponse();body=r.read()
            assert r.status==200,(path,r.status,body[:500])
            return json.loads(body),r.getheader('x-tensei-owner')
        finally:conn.close()
    rows=[];samples=[]
    with log.open('w') as handle:
        p=sp.Popen(['taskset','-c',cpus,str(binary),str(port),str(ini),str(owners)],cwd=app,env=e,stdout=handle,stderr=sp.STDOUT)
        try:
            until=time.monotonic()+90
            while 'TENSEI_HTTP_READY' not in log.read_text():
                assert p.poll() is None and time.monotonic()<until,log.read_text()[-8000:]
                time.sleep(.05)
            def canary(i):
                auth=cookies[i%2] if i%4<2 else None
                marker=f'{label}-{i}'
                row,owner=call('/__sandbox/canary?dirty='+marker if i%2==0 else '/__sandbox/canary',auth['cookie'] if auth else None)
                assert row['user']==(auth['id'] if auth else 0) and row['edit']==bool(auth and i%2==0),(i,row['user'],row['edit'])
                assert all(row[x] is None for x in ('previous','global','sql')) and row['cache'] is False and row['hook'] is False and row['rows']==0 and row['titles']==titles,(i,row)
                return row,owner
            n=max(32,3*k+2) if mode!='disposable' else 32
            counts={str(i):0 for i in range(owners)}
            for batch in range(12*owners+8):
                if min(counts.values())>=n:break
                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                    extra=list(pool.map(canary,range(batch*n,(batch+1)*n)))
                rows+=extra
                for _,owner in extra:counts[owner]+=1
            assert min(counts.values())>=n,counts
            boots={}
            for row,owner in rows:
                assert isinstance(row['boot'],str)
                boots.setdefault(owner,set()).add(row['boot'])
            if mode=='disposable':
                assert sum(map(len,boots.values()))==len(rows)
            else:
                assert len(boots)==owners and all(len(v)==1 for v in boots.values()) and len(set.union(*boots.values()))==owners
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                jit=list(pool.map(lambda _:call('/__jit'),range(32)))
            assert {owner for _,owner in jit}==set(counts)
            assert all(x['opcache'] and x['jit']['on'] and x['jit']['kind']==5 for x,_ in jit)
            assert call('/probe')[0]==json.loads(expected)
            print('TENSEKAI_WP_GATE_OK',label,counts,flush=True)
            if freshness:
                # External committed data writes must be visible without
                # recycling the already-sealed application worlds.
                def sql(statement):
                    sp.run(['docker','exec','tensekai-wp-ci-db','mysql','-h127.0.0.1','-P13306','-uwordpress','-ptensekai-ci-fixture-only','wordpress','-e',statement],check=True,capture_output=True)
                changed=['TensekaiFixture 0 updated',*titles[1:]]
                def check_titles(values):
                    seen=set()
                    for _ in range(20):
                        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                            responses=list(pool.map(lambda _:call('/probe'),range(32)))
                        for row,owner in responses:
                            assert row==dict(titles=values,user=0),(owner,row)
                            seen.add(owner)
                        if seen==set(counts):break
                    assert seen==set(counts),seen
                try:
                    sql("UPDATE wp_posts SET post_title='TensekaiFixture 0 updated' WHERE post_title='TensekaiFixture 0' AND post_type='post'")
                    check_titles(changed)
                finally:
                    sql("UPDATE wp_posts SET post_title='TensekaiFixture 0' WHERE post_title='TensekaiFixture 0 updated' AND post_type='post'")
                check_titles(titles)
                canary(100002);canary(100003)
                print('TENSEKAI_WP_COMMITTED_DATA_VISIBLE_OK',label,flush=True)
            if timed:
                lua=here.parents[1]/'benchmark-preflight/scripts/wrk.lua'
                def drain():
                    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=35)
                    try:
                        conn.request('GET','/__tensei_drain');r=conn.getresponse()
                        assert r.status==200 and r.read()==b'drained'
                    finally:conn.close()
                for c in ((1,64) if order==0 else (64,1)):
                    for sec,measure in ((3,False),(10,True)):
                        before=snapshot(p.pid) if measure else None
                        raw=sp.check_output(['taskset','-c',client,'wrk','-t'+str(min(c,4)),'-c'+str(c),'-d'+str(sec)+'s','--timeout','15s','--latency','-s',str(lua),'http://127.0.0.1:'+str(port)+'/probe','--','GET',expected],text=True,timeout=sec+40)
                        m=re.search(r'BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)',raw)
                        assert m and 'Socket errors:' not in raw and 'Non-2xx or 3xx responses:' not in raw,raw
                        n,checked,bad,elapsed,p50,p95,p99=map(int,m.groups());assert n==checked and n>0 and bad==0 and elapsed>0,raw
                        drain()
                        if measure:
                            sample=dict(concurrency=c,rps=n*1e6/elapsed,p99_ms=p99/1000,requests=n)
                            sample.update(delta(before,snapshot(p.pid),n));samples.append(sample)
                            (dest/f'wrk-{c}.txt').write_text(raw)
                assert call('/probe')[0]==json.loads(expected)
                canary(100000);canary(100001)
        finally:
            if p.poll() is None:p.send_signal(signal.SIGTERM)
            try:p.wait(timeout=40)
            except sp.TimeoutExpired:p.kill();p.wait();raise
            finally:print(log.read_text()[-10000:],flush=True)
            assert p.returncode==0,p.returncode
    text=log.read_text()
    assert text.count('TENSEI_HTTP_OWNER_DRAINED')==owners and f'TENSEI_HTTP_DRAINED owners={owners}' in text
    if mode.startswith('tracked'):
        assert text.count('TENSEI_EPOCH_SELFTEST_OK')==owners
        metrics=parse_windows(text,owners,adaptive=False)
        for owner in range(owners):
            phases=[l for l in text.splitlines() if 'TENSEI_PHASE ' in l and f'owner={owner} ' in l]
            assert sum(int(re.search(r'\brearmed=(\d+)',l).group(1)) for l in phases)>=3
    if profile:
        details=[tuple(map(int,m)) for m in re.findall(r'^TENSEI_PHP_DETAIL calls=(\d+) handle_ns=(\d+) terminate_ns=(\d+) fixture_resets=(\d+)$',text,re.M)]
        assert len(details)==owners and all(n>0 and begin>0 and end>0 and resets==0 for n,begin,end,resets in details),details
        n=sum(row[0] for row in details)
        result=dict(calls=n,mean_begin_us=sum(row[1] for row in details)/n/1000,mean_cleanup_us=sum(row[2] for row in details)/n/1000)
        print('TENSEKAI_WP_DB_PROFILE',json.dumps(result),flush=True)
        (dest/'db-profile.json').write_text(json.dumps(result,indent=2))
    (dest/'samples.json').write_text(json.dumps(samples,indent=2))
    return samples
screen=os.environ['WP_NIGHTLY_SCREEN']
if screen=='epoch':
    for k in (32,64,128):
        for owners in (1,4):run(f'gate-k{k}-{owners}','tracked-verified',owners,k)
    raw=[]
    names=[32,64,128]
    for block in range(4):
        order=names[block%3:]+names[:block%3]
        if block==3:order.reverse()
        pair={}
        for k in order:pair[str(k)]=run(f'pair-{block}-k{k}','tracked',4,k,True,block%2)
        raw.append(pair)
        (out/'raw.json').write_text(json.dumps(raw,indent=2))
    report={}
    for k in names:
        report[str(k)]={}
        for c in (1,64):
            pairs=[(next(x for x in b[str(k)] if x['concurrency']==c),next(x for x in b['128'] if x['concurrency']==c)) for b in raw]
            report[str(k)][str(c)]={m:dict(candidate=statistics.median(a[m] for a,b in pairs),baseline=statistics.median(b[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
    print('TENSEKAI_WP_EPOCH_SCREEN_RESULT',json.dumps(report),flush=True)
    (out/'summary.json').write_text(json.dumps(report,indent=2))
elif screen=='db-profile':
    run('profile-gate','tracked-verified',1,1,profile=True)
    run('profile-k128','tracked',4,128,timed=True,profile=True)
elif screen=='freshness':
    for k in (1,128):
        for owners in (1,4):run(f'freshness-k{k}-{owners}','tracked-verified',owners,k,freshness=True)
else:raise ValueError(screen)
