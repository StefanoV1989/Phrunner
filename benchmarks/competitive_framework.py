#!/usr/bin/env python3
"""Matched current-framework screening. Franken worker shim is diagnostic, not Octane/Runtime."""
import argparse, concurrent.futures, http.client, itertools, json, os, pathlib, re, statistics, subprocess as sp, tempfile, threading, time
P=argparse.ArgumentParser()
P.add_argument('--app',type=pathlib.Path,required=True)
P.add_argument('--suite',type=pathlib.Path,required=True)
P.add_argument('--binary-dir',type=pathlib.Path,required=True)
P.add_argument('--output',type=pathlib.Path,required=True)
P.add_argument('--repeats',type=int,default=3)
P.add_argument('--seconds',type=int,default=3)
P.add_argument('--concurrency',type=int,nargs='+',default=[25,64])
P.add_argument('--soak-modes',nargs='+',default=None,help='focused order and sustained-load diagnostic instead of the full matrix')
P.add_argument('--callback-jit-matrix',action='store_true')
P.add_argument('--matrix-fail-fast',action='store_true',help='abort required matrix on a rejected probe or failed sample')
P.add_argument('--matrix-probes-only',action='store_true',help='validate all selected modes/JIT/workload probes without timing')
P.add_argument('--matrix-workers',type=int,nargs='+',default=[4,32])
P.add_argument('--matrix-jits',nargs='+',choices=['disable','tracing','function'],default=['disable','tracing','function'])
P.add_argument('--matrix-modes',nargs='+',default=None)
P.add_argument('--fixed32-screen',action='store_true',help='matched real-framework routing screen with retained Fixed32 runtime')
P.add_argument('--matched-reference-matrix',action='store_true',help='allow explicit classic/official worker references in the JIT matrix')
P.add_argument('--sandbox-gate',action='store_true',help='focused sandbox isolation and sustained diagnostics')
P.add_argument('--matrix-endpoints',nargs='+',default=None,help='subset of suite workload names for focused JIT matrix')
args=P.parse_args()
ROOT=pathlib.Path(__file__).resolve().parents[1]
APP=args.app.resolve(); BIN=args.binary_dir.resolve(); OUT=args.output.resolve(); OUT.mkdir(parents=True,exist_ok=True)
S=json.loads(args.suite.read_text())
PUBLIC=S.get('public','public')
assert PUBLIC in ('public','benchmark-public')
assert (APP/PUBLIC/'index.php').is_file() and (BIN/'phrunner').is_file()
assert args.repeats>=2 and args.seconds>=2
AVAILABLE_CPUS=sorted(os.sched_getaffinity(0))
CPUS=os.environ.get('SAKER_BENCH_CPUS',','.join(map(str,AVAILABLE_CPUS[:4])))
assert CPUS and set(map(int,CPUS.split(',')))<=set(AVAILABLE_CPUS) and len(set(CPUS.split(',')))==len(CPUS.split(',')), 'invalid benchmark CPU set'
N='saker-competitive-app'
PORT=18080
MODES=['fpm','franken-classic','saker-classic','saker-native-local','saker-native-warm','franken-worker-local','franken-worker-warm']
CALLBACK_MODES=['saker-callback-'+m for m in S.get('callback_modes',['local','warm'])] if S.get('callback') else []
if CALLBACK_MODES:
    MODES+=['fpm-adapter']+CALLBACK_MODES
if S.get('official_symfony'):
    MODES+=['franken-worker-symfony-local','franken-worker-symfony-warm']
if S.get('official_octane'):
    MODES+=['franken-worker-octane']
if S.get('sandbox') or S.get('symfony_sandbox'):
    MODES+=['fpm-sandbox']
if S.get('pool'):
    MODES+=['saker-classic-pool','saker-native-local-pool','saker-native-warm-pool']
if S.get('pool') and S.get('callback'):
    MODES += [m+'-pool' for m in CALLBACK_MODES]
rows=[]; states={}
def run(a,**kw):return sp.run(a,check=True,text=True,**kw)
def out(a):return sp.check_output(a,text=True)
def request(case):
    conn=http.client.HTTPConnection('127.0.0.1',PORT,timeout=10)
    try:
        conn.request(case.get('method','GET'),case['path'],body=case.get('body'),headers=case.get('headers',{}))
        r=conn.getresponse(); body=r.read().decode('utf-8')
        assert r.status==200,(case['path'],r.status,body[:160])
        return body,{k.lower():v for k,v in r.getheaders()}
    finally:conn.close()
def verify(case):
    body,h=request(case)
    parsed=None
    if 'expected_json' in case:
        parsed=json.loads(body)
        for k,v in case['expected_json'].items():
            actual=parsed[k]
            if case.get('empty_map_equivalence') and v=={} and actual==[]:actual={}
            # FastCGI explicitly supplies HTTP_AUTHORIZATION="" when absent.
            # Only an omitted Authorization header may be normalized. Never
            # normalize a supplied credential, nonempty stale token or other field.
            if (case.get('absent_auth_equivalence') and k=='auth' and v is None
                and not any(h.lower()=='authorization' for h in case.get('headers',{}))
                and actual==''):
                actual=None
            assert actual==v,(case['path'],k,actual,v)
    if 'expected' in case:assert body==case['expected'],(case['path'],body[:160])
    for k,v in case.get('expected_headers',{}).items():assert h.get(k.lower())==v,(k,h.get(k.lower()),v)
    markers={}
    for k,field in S.get('json_markers',{}).items():
        if parsed is not None and field in parsed:markers[k]=parsed[field]
    for k,field in S.get('header_markers',{}).items():
        if field.lower() in h:markers[k]=h[field.lower()]
    return markers
def check_db():
    if 'db_check' in S:
        assert out(S['db_check']['command']).strip()==S['db_check']['expected'],'DB fixture residue'
def remove():
    sp.run(['docker','rm','-f',N],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
def laravel_manifest_preflight(mode,env,config):
    """Prepare the exact provider manifests before any generation watcher starts.
    The fixture toggles Octane providers across arms; a shared services.php
    compiled inside a watched app can trigger a deployment fence on cold boot.
    Keep the prebuilt generated metadata immutable and separate per server run.
    """
    cache=pathlib.Path(tempfile.mkdtemp(prefix='laravel-manifest-',dir=config))
    cache.chmod(0o777)
    mount='/run/saker-fixture-manifest'
    env.update(APP_RUNNING_IN_CONSOLE='false',
        APP_PACKAGES_CACHE=mount+'/packages.php',APP_SERVICES_CACHE=mount+'/services.php')
    php=r'''
        require '/app/vendor/autoload.php';
        define('SAKER_FIXTURE_OCTANE_AUTOLOAD','manifest-preflight');
        $app=require '/app/bootstrap/app.php';
        if (getenv('SAKER_COMPARE_OCTANE')==='1' || getenv('SAKER_COMPARE_SANDBOX')==='1') {
            (new \Laravel\Octane\ApplicationFactory($app->basePath()))->bootstrap($app);
        } else {
            $app->instance('request',\Illuminate\Http\Request::create('/'));
            $app->make(\Illuminate\Contracts\Http\Kernel::class)->bootstrap();
        }
    '''
    cmd=['docker','run','--rm','--network','host','--cpuset-cpus='+CPUS,
        '-v',str(APP)+':/app','-v',str(cache)+':'+mount,'--entrypoint','php']
    for k,v in env.items():cmd+=['-e',k+'='+str(v)]
    cmd+=['saker-competitive-fpm','-r',php]
    result=sp.run(cmd,text=True,capture_output=True)
    if result.returncode:
        print('LARAVEL_MANIFEST_PREFLIGHT_FAILED',mode,result.stdout,result.stderr,flush=True)
        result.check_returncode()
    import hashlib
    hashes={}
    for name in ('packages.php','services.php'):
        p=cache/name
        assert p.is_file() and p.stat().st_size>0,(mode,'missing prebuilt manifest',name)
        hashes[name]=hashlib.sha256(p.read_bytes()).hexdigest()
    print('LARAVEL_MANIFEST_PREFLIGHT',mode,json.dumps(hashes),flush=True)
    return ['-v',str(cache)+':'+mount+':ro']

def start(mode,workers,config,jit=None):
    remove()
    env=dict(S.get('environment',{}))
    warm='warm' in mode or 'sandbox' in mode
    env.update(S['warm_env'] if warm else S['local_env'])
    env['SAKER_COMPARE_FRANKEN_WORKER']='1' if mode.startswith('franken-worker') else '0'
    env['SAKER_COMPARE_CALLBACK']='1' if 'callback' in mode or mode in ('fpm-adapter','fpm-sandbox') else '0'
    env['SAKER_COMPARE_SANDBOX']='1' if 'sandbox' in mode else '0'
    if S.get('official_symfony'):
        env['SAKER_COMPARE_SYMFONY_RUNTIME']='1' if mode.startswith('franken-worker-symfony-') else '0'
        if mode.startswith('franken-worker-symfony-'):
            env.update(FRANKENPHP_RESET_KERNEL='0' if warm else '1',FRANKENPHP_LOOP_MAX='10000',APP_RUNTIME='Symfony\\Component\\Runtime\\SymfonyRuntime')
    if S.get('official_octane'):
        env['SAKER_COMPARE_OCTANE']='1' if mode=='franken-worker-octane' else '0'
        if mode=='franken-worker-octane':
            env.update(APP_BASE_PATH='/app',MAX_REQUESTS='10000',OCTANE_SERVER='frankenphp')
    if mode.endswith('-pool'):
        env.update(S['pool'])
        env.update(S.get('pool_variants',{}).get(mode,{}))
    env.update(S.get('mode_variants',{}).get(mode,{}))
    fixed32=mode=='saker-callback-isekai-warm'
    if fixed32:
        env.update(SAKER_EXPERIMENTAL_FIXED32='1',SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR='1',USE_ZEND_ALLOC='1')
    manifest_mount=laravel_manifest_preflight(mode,env,config) if S.get('sandbox') or (args.fixed32_screen and S.get('official_octane')) else []
    base=['docker','run','-d','--name',N,'--network','host','--cpuset-cpus='+CPUS,'--memory=2g','--pids-limit=512',
          '-v',str(APP)+':/app']
    base+=manifest_mount
    for k,v in env.items():base+=['-e',k+'='+str(v)]
    if jit is not None and not mode.startswith('saker'):
        assert jit in ('disable','tracing','function')
        ini=config/'reference-jit.ini'
        ini.write_text(f'opcache.jit={jit}\nopcache.jit_buffer_size={0 if jit=="disable" else 128}M\n')
        base+=['-v',str(ini)+':/usr/local/etc/php/conf.d/zzzz-saker-jit.ini:ro']
    if mode.startswith('saker'):
        p=config/'saker.toml'
        ini_path='/opt/phrunner/php.ini'
        if jit is not None:
            assert jit in ('disable','tracing','function')
            ini=config/'jit.ini'
            ini.write_text((BIN/'php.ini').read_text()+f'\n[opcache]\nopcache.jit={jit}\nopcache.jit_buffer_size={0 if jit=="disable" else 128}M\n')
            ini_path='/etc/saker-benchmark.ini'
            base+=['-v',str(ini)+':'+ini_path+':ro']
        p.write_text('[server]\nlisten="127.0.0.1:18080"\nphp_threads='+str(workers)+'\nmax_inflight='+str(workers*32 if fixed32 else 256)+'\n[application]\nroot="/app"\npublic="'+PUBLIC+'"\n[php]\nini="'+ini_path+'"\nentrypoints=["/index.php"]\npersistent='+str('native' in mode or 'callback' in mode).lower()+'\n')
        base+=['-v',str(BIN)+':/opt/phrunner:ro','-v',str(p)+':/etc/saker.toml:ro','saker-competitive-native','/opt/phrunner/phrunner','--config','/etc/saker.toml']
    elif mode in ('fpm','fpm-adapter','fpm-sandbox'):
        p=config/'fpm.conf';p.write_text('[www]\nlisten=127.0.0.1:19000\npm=static\npm.max_children='+str(workers)+'\npm.max_requests=0\nclear_env=no\ncatch_workers_output=yes\naccess.log=/dev/null\n')
        q=config/'nginx.conf';q.write_text((ROOT/'benchmark-preflight/docker/nginx.conf').read_text().replace('/app/public','/app/'+PUBLIC))
        base+=['-v',str(p)+':/usr/local/etc/php-fpm.d/zzzz-benchmark.conf:ro','-v',str(q)+':/etc/nginx/nginx.conf:ro','saker-competitive-fpm']
    else:
        p=config/'Caddyfile'
        worker=mode.startswith('franken-worker')
        # One spare Caddy PHP thread for worker control/non-worker requests.
        threads=workers+int(worker)
        p.write_text('{\n auto_https off\n admin off\n frankenphp {\n num_threads '+str(1 if worker else workers)+'\n max_threads '+str(threads)+'\n'+(' worker /app/'+PUBLIC+'/index.php '+str(workers)+'\n' if worker else '')+' }\n}\nhttp://127.0.0.1:18080 {\n root * /app/'+PUBLIC+'\n php_server\n}\n')
        base+=['-v',str(p)+':/etc/caddy/Caddyfile:ro','saker-competitive-franken']
    run(base,capture_output=True)
    import socket
    for _ in range(120):
        assert out(['docker','inspect','-f','{{.State.Running}}',N]).strip()=='true','container exited'
        try:
            with socket.create_connection(('127.0.0.1',PORT),timeout=.5):return
        except OSError:time.sleep(.25)
    raise RuntimeError('server not ready')
def stop(label):
    sp.run(['docker','stop','-t','15',N],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    p=sp.run(['docker','logs',N],capture_output=True,text=True)
    log=p.stdout+p.stderr
    if args.fixed32_screen:
        exitcode=sp.run(['docker','inspect','-f','{{.State.ExitCode}}',N],capture_output=True,text=True)
        log+='\nCOMPETITIVE_EXIT_CODE '+exitcode.stdout.strip()+'\n'
    (OUT/(label+'.log')).write_text(log)
    remove()
    return log
def mode_probes(mode, *, sequential=False):
    # Untagged mutable service is deliberately tested only on fresh-container arms.
    if S.get('symfony_sandbox') and mode in ('saker-callback-sandbox','fpm-sandbox','franken-worker-symfony-local'):
        return S['probes']+S['sandbox_probes']
    # Paired, worker-local lifecycle probes run only during the one-worker
    # sequential acceptance phase. Broadcasting these to a multi-worker
    # executor cannot prove that the dirty/clean pair sees the same context
    # and nested leases may exhaust the shared connection capacity.
    extra=S.get('mode_extra_probes',{}).get(mode,[]) if sequential else []
    if mode.endswith('-pool') and S.get('pool_probes'):
        return S['probes']+S['pool_probes']+extra
    if mode in S.get('stock_pdo_modes',[]):
        return S['probes']+S['stock_pdo_probes']
    return S['probes']

def probe(mode):
    seen=[]
    cases=mode_probes(mode,sequential=True)
    if mode=='saker-callback-isekai-warm':
        cases=[cases[i%len(cases)] for i in range(96)]
    for case in cases:
        seen.append(verify(case))
    check_db()
    a={x.get('autoload') for x in seen}; b={x.get('boot') for x in seen}
    assert None not in a,'missing autoload marker'
    persistent='native' in mode or 'worker' in mode or 'callback' in mode
    reused=len(a)==1 and (('warm' not in mode and 'sandbox' not in mode and mode!='franken-worker-octane') or (None not in b and len(b)==1))
    if mode=='saker-callback-isekai-warm':
        reused=None not in b and len(a)==len(b)==32 and {m['boot'] for m in seen[-32:]}==b and {m['autoload'] for m in seen[-32:]}==a
    if mode=='franken-worker-symfony-local' or (S.get('symfony_sandbox') and mode=='saker-callback-sandbox'):
        reused=len(a)==1 and None not in b and len(b)==len(seen)
    state=dict(autoload_generations=len(a),boot_generations=len(b),reuse_validated=persistent and reused,classification=('persistent' if reused else 'recycled-fallback') if persistent else 'classic')
    if mode in S.get('stock_pdo_modes',[]):
        ids=[m['backend'] for m in seen if 'backend' in m]
        assert len(ids)==len(S['stock_pdo_probes']) and len(set(ids))==1 and int(ids[0])>0,'stock PDO physical reuse not proven on one worker'
        state['stock_pdo_reuse_validated']=True
    return state
def snapshot(container=N):
    d=json.loads(out(['curl','-fsS','--max-time','10','--unix-socket','/var/run/docker.sock','http://localhost/containers/'+container+'/stats?stream=false&one-shot=true']))
    return int(d['cpu_stats']['cpu_usage']['total_usage']),int(d['memory_stats']['usage']),time.monotonic_ns()
def mysql_diagnostics():
    # Disposable benchmark DB only. No production credentials or SQL text.
    # Collect outside the timed HTTP load. Counter deltas include the tiny
    # observer overhead and the final drain of asynchronous resets.
    cfg=S['db_diagnostics']
    sql="""SELECT VARIABLE_NAME,VARIABLE_VALUE FROM performance_schema.global_status
        WHERE VARIABLE_NAME IN ('Connections','Threads_created','Com_commit','Com_rollback',
        'Com_select','Com_insert','Com_update','Com_delete','Com_stmt_prepare','Com_stmt_execute',
        'Com_stmt_close','Com_reset_connection','Com_set_option','Com_change_db',
        'Innodb_row_lock_waits','Innodb_row_lock_time','Innodb_log_waits',
        'Innodb_os_log_fsyncs','Innodb_data_fsyncs','Innodb_buffer_pool_reads',
        'Bytes_received','Bytes_sent');
        SELECT EVENT_NAME,COUNT_STAR,SUM_TIMER_WAIT,SUM_LOCK_TIME
        FROM performance_schema.events_statements_summary_global_by_event_name
        WHERE COUNT_STAR>0;
        SELECT EVENT_NAME,COUNT_WRITE,SUM_TIMER_WRITE,COUNT_MISC,SUM_TIMER_MISC
        FROM performance_schema.file_summary_by_event_name
        WHERE (COUNT_WRITE>0 OR COUNT_MISC>0) AND
          (EVENT_NAME LIKE 'wait/io/file/innodb/%' OR EVENT_NAME LIKE 'wait/io/file/sql/binlog%');"""
    status={}; statements={}; files={}
    for line in out(cfg['command']+['-e',sql]).splitlines():
        fields=line.split('\t')
        if len(fields)==2:status[fields[0].lower()]=int(fields[1])
        elif len(fields)==4:statements[fields[0]]=[int(v) for v in fields[1:]]
        elif len(fields)==5:files[fields[0]]=[int(v) for v in fields[1:]]
        else:raise ValueError('unexpected MySQL diagnostic row')
    assert 'connections' in status and statements,'missing MySQL diagnostics'
    return dict(status=status,statements=statements,files=files)

def pg_diagnostics():
    # Dedicated disposable database only. Statistics may be reported with
    # a delay; connection and WAL deltas are diagnostic rather than gates.
    cfg=S['pg_diagnostics']
    sql="""SELECT sessions,xact_commit,xact_rollback,blks_read,blks_hit,tup_returned,tup_fetched,tup_inserted,tup_updated,tup_deleted,deadlocks FROM pg_stat_database WHERE datname=current_database();"""
    keys=('sessions','xact_commit','xact_rollback','blks_read','blks_hit','tup_returned','tup_fetched','tup_inserted','tup_updated','tup_deleted','deadlocks')
    values=out(cfg['command']+[sql]).strip().split('|')
    assert len(values)==len(keys),values
    return dict(zip(keys,map(int,values)))

def mysql_delta(before,after,requests):
    def delta(a,b):
        return {k:v-a.get(k,0) for k,v in b.items() if v!=a.get(k,0)}
    status=delta(before['status'],after['status'])
    statements={}
    for name,values in after['statements'].items():
        d=[v-x for v,x in zip(values,before['statements'].get(name,[0,0,0]))]
        if d[0]:
            statements[name]=dict(count=d[0],per_request=d[0]/requests,
                total_ms=d[1]/1e9,mean_us=d[1]/d[0]/1e6,lock_ms=d[2]/1e9)
    files={}
    for name,values in after['files'].items():
        d=[v-x for v,x in zip(values,before['files'].get(name,[0,0,0,0]))]
        if d[0] or d[2]:
            files[name]=dict(writes=d[0],write_ms=d[1]/1e9,misc=d[2],misc_ms=d[3]/1e9)
    return dict(status=status,statements=statements,files=files)

def load(case,c,seconds,label):
    raw=out(['taskset','-c',CPUS,'wrk','-t'+str(min(c,4,len(CPUS.split(',')))),'-c'+str(c),'-d'+str(seconds)+'s','--timeout','10s','--latency','-s',str(ROOT/'benchmark-preflight/scripts/wrk.lua'),'http://127.0.0.1:'+str(PORT)+case['path'],'--',case.get('method','GET'),case['expected']])
    (OUT/(label+'.wrk.txt')).write_text(raw)
    m=re.search(r'BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)',raw)
    assert m and 'Socket errors:' not in raw and 'Non-2xx or 3xx responses:' not in raw,(label,raw)
    n,checked,bad,d,p50,p95,p99=map(int,m.groups())
    assert n>0 and n==checked and bad==0 and d>0,(label,m.groups())
    return dict(rps=n*1e6/d,requests=n,p50_ms=p50/1000,p95_ms=p95/1000,p99_ms=p99/1000)
def save():
    (OUT/'states.json').write_text(json.dumps(states,indent=2))
    (OUT/'samples.json').write_text(json.dumps(rows,indent=2))
def soak(config):
    """Diagnostic, not a replacement for paired repeated competitive results."""
    assert args.soak_modes and set(args.soak_modes)<=set(MODES)
    assert len(S['workloads'])==1,'focused diagnostic requires one workload'
    case=S['workloads'][0]
    samples=[]
    def save_soak():
        (OUT/'soak-samples.json').write_text(json.dumps(samples,indent=2))
    def checked_window(mode,label,c,seconds,markers):
        done=threading.Event()
        seen=[]
        def canaries():
            while not done.is_set():
                for probe_case in S['probes']:
                    if done.is_set():break
                    seen.append(verify(probe_case))
                done.wait(.1)
        cpu0,mem0,t0=snapshot()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            future=ex.submit(canaries)
            try:
                row=load(case,c,seconds,label)
            finally:
                done.set()
            future.result()
        cpu1,mem1,t1=snapshot()
        assert seen and cpu1>=cpu0 and t1>t0
        markers.extend(seen)
        verify(case);check_db()
        row.update(runtime=mode,label=label,concurrency=c,seconds=seconds,canaries=len(seen),
            cpu_pct=(cpu1-cpu0)/(t1-t0)*100,memory_before_mib=mem0/1048576,
            memory_after_mib=mem1/1048576,autoload_generations=len({m.get('autoload') for m in markers}),
            boot_generations=len({m.get('boot') for m in markers}))
        samples.append(row);save_soak()
        print('SAKER_CALLBACK_DIAGNOSTIC',json.dumps(row),flush=True)
    for mode in args.soak_modes:
        assert states[mode]['accepted'] and states[mode]['reuse_validated'],(mode,states[mode])
        for phase,windows in [('25-first',[(25,8),(64,8)]),('64-first',[(64,8),(25,8)]),
                ('sustained',[(64,10)]*6)]:
            label='diagnostic-'+mode+'-'+phase
            markers=[]
            try:
                start(mode,4,config)
                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                    markers.extend(executor.map(verify,S['probes']*8))
                for i,(c,seconds) in enumerate(windows):
                    # Equal warmup for each order/soak window.
                    load(case,c,2,label+'-'+str(i)+'-warm')
                    checked_window(mode,label+'-'+str(i),c,seconds,markers)
                markers.extend(verify(p) for p in S['probes'])
                check_db()
            finally:
                log=stop(label)
            auto={m.get('autoload') for m in markers}
            assert None not in auto
            if mode.startswith('saker-callback'):
                rotations=[l for l in log.splitlines() if l.startswith('SAKER_PERSISTENT_ROTATE ')]
                assert all(l=='SAKER_PERSISTENT_ROTATE reason=request-limit requests=10000' for l in rotations),rotations
                assert len(auto)<=4+len(rotations),(mode,phase,len(auto),len(rotations))
                assert 'SAKER_NATIVE_RECYCLE' not in log and 'SAKER_NATIVE_REQUEST_REJECTED' not in log
                if 'warm' in mode:
                    boots={}
                    for m in markers:
                        assert m.get('boot') is not None
                        boots.setdefault(m['autoload'],set()).add(m['boot'])
                    assert all(len(b)==1 for b in boots.values()),(mode,phase,'warm boot changed within generation')
                print('SAKER_CALLBACK_ROTATION_CHECK',mode,phase,len(auto),len(rotations),flush=True)
    print('SAKER_CALLBACK_SOAK_OK',len(samples),flush=True)

def callback_jit_matrix(config):
    """Same host, fresh process per sample; no canaries during timed C1 or load."""
    modes=CALLBACK_MODES + ([m+'-pool' for m in CALLBACK_MODES] if S.get('pool') else []) + list(S.get('pool_variants',{})) + list(S.get('mode_variants',{}))
    if args.matched_reference_matrix:
        assert (S.get('official_octane') or S.get('official_symfony') or S.get('plain_php')) and (S.get('pool') or args.fixed32_screen) and args.matrix_modes, 'explicit matched comparison required'
        modes += ['saker-classic','saker-classic-pool']
        if args.fixed32_screen:
            assert not S.get('pool'),'routing screen only'
            modes+=['saker-callback-isekai-warm']
        if S.get('official_octane'):modes += ['fpm','franken-classic','franken-worker-octane']
        if S.get('official_symfony'):modes += ['fpm','franken-classic','franken-worker-symfony-warm']
    if args.matrix_modes is not None:
        assert len(set(args.matrix_modes))==len(args.matrix_modes) and set(args.matrix_modes)<=set(modes),args.matrix_modes
        modes=args.matrix_modes
    assert modes,'no callback modes'
    assert len(set(args.matrix_workers))==len(args.matrix_workers) and all(1<=w<=64 for w in args.matrix_workers),args.matrix_workers
    assert len(set(args.matrix_jits))==len(args.matrix_jits),args.matrix_jits
    workloads=[c for c in S['workloads'] if args.matrix_endpoints is None or c['name'] in args.matrix_endpoints]
    assert workloads and (args.matrix_endpoints is None or set(args.matrix_endpoints)=={c['name'] for c in workloads})
    jits=args.matrix_jits
    combos=list(itertools.product(modes,args.matrix_workers,jits,workloads,args.concurrency))
    probes={}
    failures=[]
    def jit_status(jit):
        data=json.loads(request({'path':'/__jit'})[0])
        assert data['opcache'],('OPcache unavailable',data)
        info=data['jit'] or {}
        if jit=='disable':
            assert not info.get('on',False),('JIT unexpectedly on',data)
        else:
            assert info.get('enabled') and info.get('on') and info.get('kind')=={'tracing':5,'function':0}[jit],('JIT not active as requested',jit,data)
            assert info.get('buffer_size',0)>0,('missing JIT buffer',data)
        return data
    def lifecycle(mode,workers,markers,log):
        auto={m.get('autoload') for m in markers}
        assert None not in auto and auto
        if 'callback' not in mode:
            if mode in ('franken-worker-octane','franken-worker-symfony-warm'):
                boots={}
                for marker in markers:
                    assert marker.get('boot') is not None
                    boots.setdefault(marker['autoload'],set()).add(marker['boot'])
                assert all(len(b)==1 for b in boots.values()),'Octane boot changed within generation'
                # Competitor rotation counters have a different format.
                return len(auto),None
            assert len(auto)==len(markers),'classic unexpectedly retained autoload generation'
            return len(auto),None
        rotations=[l for l in log.splitlines() if l.startswith('SAKER_PERSISTENT_ROTATE ')]
        assert all(l=='SAKER_PERSISTENT_ROTATE reason=request-limit requests=10000' for l in rotations),rotations
        capacity=workers*32 if mode=='saker-callback-isekai-warm' else workers
        assert len(auto)<=capacity+len(rotations),(mode,capacity,len(auto),len(rotations))
        assert 'SAKER_NATIVE_RECYCLE' not in log and 'SAKER_NATIVE_REQUEST_REJECTED' not in log
        if mode=='saker-callback-isekai-warm':
            assert 'ISEKAI_WARM_FIXED32_READY' in log and 'ISEKAI_WARM_FIXED32_DRAINED' in log and 'COMPETITIVE_EXIT_CODE 0\n' in log and 'zend_mm_heap corrupted' not in log, 'Fixed32 did not shut down cleanly'
        if S.get('symfony_sandbox') and mode=='saker-callback-sandbox':
            boots=[m.get('boot') for m in markers]
            assert None not in boots and len(set(boots))==len(boots),'sandbox reused a request kernel'
        if 'warm' in mode or (S.get('sandbox') and 'sandbox' in mode):
            boots={}
            for m in markers:
                assert m.get('boot') is not None
                boots.setdefault(m['autoload'],set()).add(m['boot'])
            assert all(len(b)==1 for b in boots.values()),'warm boot changed within generation'
        return len(auto),len(rotations)
    def persist():
        (OUT/'jit-probes.json').write_text(json.dumps(probes,indent=2))
        (OUT/'jit-failures.json').write_text(json.dumps(failures,indent=2))
        (OUT/'jit-samples.json').write_text(json.dumps(rows,indent=2))
    for mode,jit in itertools.product(modes,jits):
        label='jit-probe-'+mode+'-'+jit
        try:
            start(mode,1,config,jit)
            state=probe(mode)
            if 'callback' in mode or mode.startswith('franken-worker'):
                assert state['reuse_validated'],state
            else:
                assert state['classification']=='classic' and state['autoload_generations']==len(mode_probes(mode)),state
            for case in workloads:verify(case)
            probes[mode+'-'+jit]=dict(state,accepted=True,jit_status=jit_status(jit))
        except (AssertionError,RuntimeError,OSError,ValueError,KeyError,http.client.HTTPException,sp.CalledProcessError) as e:
            probes[mode+'-'+jit]=dict(accepted=False,reason=str(e))
            print('SAKER_CALLBACK_JIT_PROBE_REJECTED',mode,jit,repr(e),flush=True)
        finally:
            log=stop(label)
            if mode=='saker-callback-isekai-warm' and probes.get(mode+'-'+jit,{}).get('accepted'):
                if ('SAKER_NATIVE_RECYCLE' in log or 'SAKER_NATIVE_REQUEST_REJECTED' in log or 'COMPETITIVE_EXIT_CODE 0\n' not in log):
                    probes[mode+'-'+jit].update(accepted=False,reason='Fixed32 probe recycled or failed shutdown')
            persist()
    if args.matrix_fail_fast or args.matrix_probes_only or args.fixed32_screen:
        rejected=[key for key,state in probes.items() if not state['accepted']]
        assert not rejected,('required callback probes rejected',rejected)
    if args.matrix_probes_only:
        print('SAKER_CALLBACK_JIT_PROBES_OK',len(probes),flush=True)
        return
    # Interleave configuration order across rounds, never compare a later
    # concurrency window on an older application with a fresh earlier window.
    for rnd in range(args.repeats):
        offset=(rnd*max(1,len(combos)//args.repeats))%len(combos)
        order=combos[offset:]+combos[:offset]
        if rnd%2:order=list(reversed(order))
        for mode,workers,jit,case,c in order:
            if not probes[mode+'-'+jit]['accepted']:continue
            label=f'jit-r{rnd}-{mode}-w{workers}-{jit}-{case["name"]}-c{c}'
            markers=[];row=None
            try:
                start(mode,workers,config,jit)
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
                    markers.extend(ex.map(verify,mode_probes(mode)*max(8,workers)))
                verify(case)
                load(case,c,3,label+'-warm')
                before_jit=jit_status(jit)
                if S.get('db_diagnostics'):
                    db_before=mysql_diagnostics()
                    db_cpu0,_,db_t0=snapshot(S['db_diagnostics']['container'])
                if S.get('pg_diagnostics'):
                    pg_before=pg_diagnostics()
                    pg_cpu0,_,pg_t0=snapshot(S['pg_diagnostics']['container'])
                cpu0,mem0,t0=snapshot()
                row=load(case,c,args.seconds,label)
                cpu1,mem1,t1=snapshot()
                if S.get('db_diagnostics'):
                    db_cpu1,db_mem,db_t1=snapshot(S['db_diagnostics']['container'])
                    db_after=mysql_diagnostics()
                    row['mysql_diagnostics']=mysql_delta(db_before,db_after,row['requests'])
                    row['mysql_diagnostics'].update(cpu_pct=(db_cpu1-db_cpu0)/(db_t1-db_t0)*100,ram_mib=db_mem/1048576)
                if S.get('pg_diagnostics'):
                    pg_cpu1,pg_mem,pg_t1=snapshot(S['pg_diagnostics']['container'])
                    pg_after=pg_diagnostics()
                    row['pg_diagnostics']=dict(status={k:v-pg_before[k] for k,v in pg_after.items()},
                        cpu_pct=(pg_cpu1-pg_cpu0)/(pg_t1-pg_t0)*100,ram_mib=pg_mem/1048576)
                after_jit=jit_status(jit)
                verify(case);check_db()
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
                    markers.extend(ex.map(verify,mode_probes(mode)*max(8,workers)))
                check_db()
                assert cpu1>=cpu0 and t1>t0
                row.update(runtime=mode,workers=workers,jit=jit,round=rnd,endpoint=case['name'],concurrency=c,
                    cpu_pct=(cpu1-cpu0)/(t1-t0)*100,ram_before_mib=mem0/1048576,ram_mib=mem1/1048576,
                    jit_before=before_jit,jit_after=after_jit)
            except (AssertionError,RuntimeError,OSError,ValueError,KeyError,http.client.HTTPException,sp.CalledProcessError) as e:
                failures.append(dict(label=label,reason=str(e)));row=None
            finally:
                log=stop(label)
            if row is not None:
                try:
                    row['sampled_generations'],row['scheduled_rotations']=lifecycle(mode,workers,markers,log)
                    if mode in S.get('stock_pdo_modes',[]):
                        ids=[m['backend'] for m in markers if 'backend' in m]
                        assert ids and all(int(x)>0 for x in ids) and len(set(ids))<=workers+(row['scheduled_rotations'] or 0),'stock PDO reuse not proven under load'
                        row['stock_pdo_reuse']=dict(observations=len(ids),physical_ids=len(set(ids)),clean_workload_only=True)
                    if mode.endswith('-pool') and case.get('uses_database',True):
                        if S.get('pool_variants',{}).get(mode,{}).get('SAKER_MYSQL_HANDLE_POOL')=='1':
                            m=re.search(r'MYSQL_HANDLE_POOL_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) denied=(\d+) drained=true',log)
                            assert m and int(m[2])>0 and int(m[3])>=int(m[2]) and int(m[4])==0 and int(m[5])==0,'mysqlnd handle reuse/reset not proven'
                            assert 'MYSQL_NATIVE_PHYSICAL leases=' not in log,'unexpected wire bridge active'
                            v=S['pool_variants'][mode]
                            policy='MYSQL_HANDLE_POLICY reset='+v.get('SAKER_MYSQL_HANDLE_RESET','change-user')+' health='+v.get('SAKER_MYSQL_HANDLE_HEALTH','ping')
                            assert policy in log,'incorrect handle policy'
                            row['handle_policy']=policy
                            row['native_pool']=dict(created=int(m[1]),reused=int(m[2]),reset=int(m[3]),discarded=int(m[4]),denied=int(m[5]),drained=True)
                        elif S.get('database_engine')=='postgres':
                            m=re.search(r'POSTGRES_LIBPQ_POOL_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) saturated=(\d+) drained=true',log)
                            assert m and int(m[2])>0 and int(m[3])>=int(m[2]) and int(m[4])==0 and int(m[5])==0,'PostgreSQL physical reuse/reset not proven'
                            row['native_pool']=dict(created=int(m[1]),reused=int(m[2]),reset=int(m[3]),discarded=int(m[4]),saturated=int(m[5]),drained=True)
                        else:
                            a=re.search(r'MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true',log)
                            b=re.search(r'MYSQL_NATIVE_PHYSICAL leases=(\d+)',log)
                            assert a and b and int(a[2])>0 and int(a[4])==0 and int(b[1])>0,'physical pool reuse not proven'
                            row['native_pool']=dict(created=int(a[1]),reused=int(a[2]),reset=int(a[3]),discarded=int(a[4]),leases=int(b[1]),drained=True)
                            row['native_pool_profile']=[line for line in log.splitlines() if line.startswith(('MYSQL_PROXY_PROFILE ','MYSQL_NATIVE_PROFILE_BYTES ','MYSQL_NATIVE_DIRECT_AUTH ','MYSQL_NATIVE_PHYSICAL ','MYSQL_NATIVE_ACQUISITION '))]
                            if S.get('db_diagnostics'):
                                assert int(a[3])>=int(b[1]),'logical lease without acknowledged reset'
                            if S.get('pool_variants'):
                                want_poll=S['pool_variants'].get(mode,{}).get('PHRUNNER_NATIVE_MYSQL_POLL_READ')=='1'
                                assert ('MYSQL_NATIVE_READ_PATH poll='+str(want_poll).lower()) in log,'incorrect read path'
                                row['native_poll_read']=want_poll
                            if any('PHRUNNER_NATIVE_MYSQL_SYNC_RESET' in v for v in S.get('pool_variants',{}).values()):
                                want_sync=S['pool_variants'].get(mode,{}).get('PHRUNNER_NATIVE_MYSQL_SYNC_RESET')=='1'
                                assert ('MYSQL_NATIVE_RESET_PATH sync='+str(want_sync).lower()) in log,'incorrect reset path'
                                row['native_sync_reset']=want_sync
                    rows.append(row)
                    print('SAKER_CALLBACK_JIT_SAMPLE',json.dumps(row),flush=True)
                except AssertionError as e:
                    failures.append(dict(label=label,reason=str(e)))
            persist()
            if args.matrix_fail_fast and failures:
                raise AssertionError(('required callback sample failed',failures[-1]))
    report=['# Matched framework JIT and worker-count screening' if args.matched_reference_matrix else '# Callback JIT and worker-count screening','',
        'Same host, fresh server per sample, 3s warmup; verified HTTP JIT status, exact body parity, concurrent isolation before/after. Cgroup memory includes cache. Incomplete configurations excluded.','',
        'Fixed32 screen: four OS owner threads (up to 128 resident worlds), not four resident PHP workers. Same CPU set and memory cap across arms. Routing only, no DB or Cairo claim.' if args.fixed32_screen else '',
        '| Runtime | Workers | JIT | Endpoint | C | RPS median | p95 ms | p99 ms | CPU % | RAM MiB |',
        '|---|---:|---|---|---:|---:|---:|---:|---:|---:|']
    for mode,w,jit,case,c in combos:
        g=[r for r in rows if (r['runtime'],r['workers'],r['jit'],r['endpoint'],r['concurrency'])==(mode,w,jit,case['name'],c)]
        if len(g)!=args.repeats:continue
        med=lambda k:statistics.median(r[k] for r in g)
        report.append(f"| {mode} | {w} | {jit} | {case['name']} | {c} | {med('rps'):.0f} | {med('p95_ms'):.3f} | {med('p99_ms'):.3f} | {med('cpu_pct'):.1f} | {med('ram_mib'):.1f} |")
    report+=['',f'Completed samples: {len(rows)}/{len(combos)*args.repeats}',f'Failed samples: {len(failures)}']
    summary='\n'.join(report)+'\n'
    (OUT/'jit-report.md').write_text(summary)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:f.write(summary)
    print(summary,flush=True)
    assert len(rows)==len(combos)*args.repeats,('incomplete callback JIT matrix',len(rows),len(combos)*args.repeats)

def sandbox_gate(config):
    """Extra sandbox state contract; do not confuse it with arbitrary PHP isolation."""
    assert S.get('sandbox') and S.get('official_octane')
    samples=[]; results={}
    def persist():
        (OUT/'sandbox-gate.json').write_text(json.dumps(results,indent=2))
        (OUT/'sandbox-soak.json').write_text(json.dumps(samples,indent=2))
    def canary(i):
        token='sandbox-'+str(i) if i%2==0 else None
        path='route-'+str(i)
        return dict(path='/__sandbox/'+path,headers={'X-Fixture-Identity':token} if token else {},
            expected_json=dict(previous_config=None,previous_binding=None,config=token,binding=token,
                scope=token,identity=token,route=path,request_binding=True,application_binding=True))
    def profile():
        data=json.loads(request({'path':'/__sandbox_profile'})[0])
        assert data['memory_used']>0 and data['memory_allocated']>=data['memory_used']
        assert isinstance(data['gc'],dict) and data.get('autoload') and data.get('boot')
        return data
    modes=('franken-worker-octane','saker-callback-sandbox')
    case=S['workloads'][0]
    errors=[]
    for mode in modes:
        results[mode]={}
        for workers in (1,4,32):
            label=f'sandbox-gate-{mode}-w{workers}'
            markers=[];profiles=[];failure=None;rotations=[]
            try:
                start(mode,workers,config)
                state=probe(mode) if workers==1 else None
                if state is not None:assert state['reuse_validated'],state
                # Different route and identity every call. A single worker
                # guarantees consecutive requests hit the same resident root.
                if workers==1:
                    markers.extend(verify(canary(i)) for i in range(128))
                    assert len({m['autoload'] for m in markers})==1
                else:
                    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
                        markers.extend(ex.map(verify,(canary(i) for i in range(512))))
                profiles.append(profile())
                if workers>1:
                    for i in range(6):
                        name=label+'-'+str(i)
                        done=threading.Event()
                        def live():
                            n=0
                            while not done.is_set():
                                for k in range(8):
                                    if done.is_set():break
                                    markers.append(verify(canary(100000+i*100000+n)))
                                    n+=1
                                done.wait(.05)
                            return n
                        load(case,64,2,name+'-warm')
                        cpu0,mem0,t0=snapshot()
                        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                            future=ex.submit(live)
                            try:row=load(case,64,10,name)
                            finally:done.set()
                            n=future.result()
                        cpu1,mem1,t1=snapshot()
                        assert n>0 and cpu1>=cpu0 and t1>t0
                        profiles.append(profile())
                        verify(case);check_db()
                        row.update(runtime=mode,workers=workers,window=i,canaries=n,cpu_pct=(cpu1-cpu0)/(t1-t0)*100,
                            memory_before_mib=mem0/1048576,memory_after_mib=mem1/1048576,php_profile=profiles[-1])
                        samples.append(row);persist()
                        print('SAKER_SANDBOX_SOAK',json.dumps(row),flush=True)
                    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
                        markers.extend(ex.map(verify,(canary(i) for i in range(900000,900512))))
                check_db()
                boots={}
                for m in markers:
                    assert m.get('autoload') is not None and m.get('boot') is not None
                    boots.setdefault(m['autoload'],set()).add(m['boot'])
                assert all(len(b)==1 for b in boots.values()),'bootstrap changed within worker generation'
            except (AssertionError,RuntimeError,OSError,ValueError,KeyError,http.client.HTTPException,sp.CalledProcessError) as e:
                failure=str(e)
            finally:
                log=stop(label)
                if mode.startswith('saker-'):
                    rotations=[l for l in log.splitlines() if l.startswith('SAKER_PERSISTENT_ROTATE ')]
                    if (any(l!='SAKER_PERSISTENT_ROTATE reason=request-limit requests=10000' for l in rotations)
                        or 'SAKER_NATIVE_RECYCLE' in log or 'SAKER_NATIVE_REQUEST_REJECTED' in log):
                        failure=failure or 'unexpected worker recycle/reject'
                    if len({m.get('autoload') for m in markers})>workers+len(rotations):
                        failure=failure or 'unexplained worker generations'
                results[mode][str(workers)]=dict(accepted=failure is None,reason=failure,canaries=len(markers),
                    sampled_generations=len({m.get('autoload') for m in markers}),logged_saker_rotations=len(rotations),
                    profiles=profiles)
                persist()
                print('SAKER_SANDBOX_GATE',mode,workers,json.dumps(results[mode][str(workers)]),flush=True)
                if failure is not None:errors.append((mode,workers,failure))
    assert not errors,errors

# A fixture-only compatibility trampoline. Not an official framework worker adapter.
compat=APP/S.get('compat','compat.php')
original=compat.read_text()
needle='        if ($native_http) {\n            $callback();'
assert original.count(needle)==1
compat.write_text(original.replace(needle,'        if ($native_http) {\n            if (getenv("SAKER_COMPARE_FRANKEN_WORKER")==="1" && function_exists("frankenphp_handle_request")) {\n                while (frankenphp_handle_request($callback)) {}\n                return;\n            }\n            $callback();'))
try:
    if args.sandbox_gate:
        (OUT/'cpu-set.txt').write_text(CPUS)
        with tempfile.TemporaryDirectory() as td:
            sandbox_gate(pathlib.Path(td))
        raise SystemExit(0)
    if args.callback_jit_matrix:
        (OUT/'cpu-set.txt').write_text(CPUS)
        (OUT/'native-image.txt').write_text(out(['docker','image','inspect','saker-competitive-native','--format','{{.Id}} {{json .RepoDigests}}']))
        if args.matched_reference_matrix:
            # Matched classic Saker arms do not require external reference images.
            # Keep strict provenance checks for every external runtime actually selected.
            selected=args.matrix_modes or []
            references=[image for image in ('fpm','franken')
                        if any(mode==image or mode.startswith(image+'-') for mode in selected)]
            for image in references:
                (OUT/(image+'-image.txt')).write_text(out(['docker','image','inspect','saker-competitive-'+image,'--format','{{.Id}} {{json .RepoDigests}}']))
                (OUT/(image+'-php.txt')).write_text(out(['docker','run','--rm','--entrypoint','php','saker-competitive-'+image,'-v'])+out(['docker','run','--rm','--entrypoint','php','saker-competitive-'+image,'-m']))
            if 'franken' in references:
                (OUT/'franken-version.txt').write_text(out(['docker','run','--rm','--entrypoint','frankenphp','saker-competitive-franken','version']))
        with tempfile.TemporaryDirectory() as td:
            callback_jit_matrix(pathlib.Path(td))
        raise SystemExit(0)
    # All arms see the same immutable app and synthetic fixture state.
    for image in ('fpm','franken','native'):
        (OUT/(image+'-image.txt')).write_text(out(['docker','image','inspect','saker-competitive-'+image,'--format','{{.Id}} {{json .RepoDigests}}']))
    for image in ('fpm','franken'):
        (OUT/(image+'-php.txt')).write_text(out(['docker','run','--rm','--entrypoint','php','saker-competitive-'+image,'-v'])+out(['docker','run','--rm','--entrypoint','php','saker-competitive-'+image,'-m']))
    (OUT/'franken-version.txt').write_text(out(['docker','run','--rm','--entrypoint','frankenphp','saker-competitive-franken','version']))
    (OUT/'cpu-set.txt').write_text(CPUS)
    with tempfile.TemporaryDirectory() as td:
        config=pathlib.Path(td)
        for mode in MODES:
            try:
                start(mode,1,config)
                state=probe(mode)
                for case in S['workloads']:verify(case)
                if (mode.startswith('franken-worker') or 'callback' in mode) and not state['reuse_validated']:raise AssertionError('worker reuse not validated')
                states[mode]=dict(state,accepted=True)
            except (AssertionError,RuntimeError,OSError,ValueError,KeyError,http.client.HTTPException,sp.CalledProcessError) as e:
                states[mode]=dict(accepted=False,reason=str(e))
            finally:
                stop('probe-'+mode); save()
            print('COMPETITIVE_PROBE',mode,json.dumps(states[mode]),flush=True)
        assert states['fpm']['accepted'] and states['franken-classic']['accepted'] and states['saker-classic']['accepted'],'mandatory classic reference failed'
        if args.soak_modes:
            soak(config)
            raise SystemExit(0)
        for rnd in range(args.repeats):
            order=MODES[rnd%len(MODES):]+MODES[:rnd%len(MODES)]
            for mode in order:
                if not states[mode]['accepted'] or states[mode].get('timing_failed'):continue
                label=f'r{rnd}-{mode}'
                batch=[]
                try:
                    start(mode,4,config)
                    for case in mode_probes(mode):verify(case)
                    check_db()
                    # Exercise alternating per-request canaries concurrently on the actual 4-worker runtime.
                    if S.get('callback'):
                        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                            list(executor.map(verify,mode_probes(mode)*8))
                    for case in S['workloads']:
                        verify(case)
                        for c in (list(reversed(args.concurrency)) if (S.get('sandbox') or S.get('symfony_sandbox')) and rnd%2 else args.concurrency):
                            name=label+'-'+case['name']+'-c'+str(c)
                            load(case,c,2,name+'-warm')
                            cpu0,_,t0=snapshot()
                            row=load(case,c,args.seconds,name)
                            cpu1,ram,t1=snapshot()
                            assert cpu1>=cpu0 and t1>t0
                            verify(case);check_db()
                            batch.append(dict(runtime=mode,classification=states[mode]['classification'],round=rnd,endpoint=case['name'],concurrency=c,cpu_pct=(cpu1-cpu0)/(t1-t0)*100,ram_mib=ram/1048576,**row))
                    for case in mode_probes(mode):verify(case)
                    if S.get('callback'):
                        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                            list(executor.map(verify,mode_probes(mode)*8))
                    check_db()
                except (AssertionError,RuntimeError,OSError,ValueError,KeyError,http.client.HTTPException,sp.CalledProcessError) as e:
                    states[mode]['timing_failed']=str(e)
                finally:
                    log=stop(label)
                    if mode.endswith('-pool') and not states[mode].get('timing_failed'):
                        a=re.search(r'MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true',log)
                        b=re.search(r'MYSQL_NATIVE_PHYSICAL leases=(\d+)',log)
                        if not(a and b and int(a[2])>0 and int(b[1])>0 and int(a[4])==0):
                            states[mode]['timing_failed']='physical pool reuse not proven'
                    if states[mode].get('classification')=='persistent' and mode.startswith('saker') and ('SAKER_NATIVE_RECYCLE' in log or 'SAKER_NATIVE_REQUEST_REJECTED' in log):
                        states[mode]['timing_failed']='native recycle under load'
                    if not states[mode].get('timing_failed'):
                        rows.extend(batch)
                    save()
        report=['# Competitive framework screening', '', 'Matched within the same framework, JIT disabled; franken-worker-local/warm are diagnostic shims; franken-worker-symfony-local/warm use official Symfony Runtime; franken-worker-octane uses the official Octane sandbox worker (10000-request limit matched to Saker for official arms). Native fallback is explicitly non-persistent. Raw Docker memory includes cache.','', '| Runtime | Endpoint | C | RPS median | p95 ms | p99 ms | CPU % | RAM MiB | Class |','|---|---|---:|---:|---:|---:|---:|---:|---|']
        for mode in MODES:
            for case in S['workloads']:
                for c in args.concurrency:
                    g=[x for x in rows if x['runtime']==mode and x['endpoint']==case['name'] and x['concurrency']==c]
                    if len(g)!=args.repeats or states[mode].get('timing_failed'):continue
                    med=lambda k:statistics.median(x[k] for x in g)
                    report.append(f"| {mode} | {case['name']} | {c} | {med('rps'):.0f} | {med('p95_ms'):.3f} | {med('p99_ms'):.3f} | {med('cpu_pct'):.1f} | {med('ram_mib'):.1f} | {states[mode]['classification']} |")
        report+=['','## Excluded / exploratory arms','',json.dumps(states,indent=2)]
        text='\n'.join(report)+'\n';(OUT/'report.md').write_text(text)
        if os.environ.get('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:f.write(text)
        print(text,flush=True)
        assert all(not states[m].get('timing_failed') for m in ('fpm','franken-classic','saker-classic')),'mandatory reference load failed'
        if S.get('official_octane'):
            assert states['franken-worker-octane']['accepted'] and not states['franken-worker-octane'].get('timing_failed'),'official Octane worker comparison incomplete'
        if S.get('official_symfony'):
            assert all(states[m]['accepted'] and not states[m].get('timing_failed') for m in ('franken-worker-symfony-local','franken-worker-symfony-warm')),'official Symfony worker comparison incomplete'
        if S.get('callback'):
            required=['fpm-adapter']+(['fpm-sandbox'] if S.get('sandbox') or S.get('symfony_sandbox') else [])
            if S.get('sandbox') or S.get('symfony_sandbox'):
                m='saker-callback-sandbox'
                assert states[m]['accepted'] and not states[m].get('timing_failed'),'sandbox failed acceptance'
            assert all(states[m]['accepted'] and not states[m].get('timing_failed') for m in required),'adapter classic fallback failed'
            assert any(states[m]['accepted'] and not states[m].get('timing_failed') for m in CALLBACK_MODES),'no correct reusable callback adapter'
finally:
    compat.write_text(original)
    remove()
