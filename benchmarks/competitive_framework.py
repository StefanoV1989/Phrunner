#!/usr/bin/env python3
"""Matched current-framework screening. Franken worker shim is diagnostic, not Octane/Runtime."""
import argparse, concurrent.futures, http.client, json, os, pathlib, re, statistics, subprocess as sp, tempfile, threading, time
P=argparse.ArgumentParser()
P.add_argument('--app',type=pathlib.Path,required=True)
P.add_argument('--suite',type=pathlib.Path,required=True)
P.add_argument('--binary-dir',type=pathlib.Path,required=True)
P.add_argument('--output',type=pathlib.Path,required=True)
P.add_argument('--repeats',type=int,default=3)
P.add_argument('--seconds',type=int,default=3)
P.add_argument('--concurrency',type=int,nargs='+',default=[25,64])
P.add_argument('--soak-modes',nargs='+',default=None,help='focused order and sustained-load diagnostic instead of the full matrix')
args=P.parse_args()
ROOT=pathlib.Path(__file__).resolve().parents[1]
APP=args.app.resolve(); BIN=args.binary_dir.resolve(); OUT=args.output.resolve(); OUT.mkdir(parents=True,exist_ok=True)
S=json.loads(args.suite.read_text())
PUBLIC=S.get('public','public')
assert PUBLIC in ('public','benchmark-public')
assert (APP/PUBLIC/'index.php').is_file() and (BIN/'phrunner').is_file()
assert args.repeats>=2 and args.seconds>=2
CPUS=','.join(map(str,sorted(os.sched_getaffinity(0))[:4]))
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
def start(mode,workers,config):
    remove()
    env=dict(S.get('environment',{}))
    warm='warm' in mode
    env.update(S['warm_env'] if warm else S['local_env'])
    env['SAKER_COMPARE_FRANKEN_WORKER']='1' if mode.startswith('franken-worker') else '0'
    env['SAKER_COMPARE_CALLBACK']='1' if 'callback' in mode or mode=='fpm-adapter' else '0'
    if S.get('official_symfony'):
        env['SAKER_COMPARE_SYMFONY_RUNTIME']='1' if mode.startswith('franken-worker-symfony-') else '0'
        if mode.startswith('franken-worker-symfony-'):
            env.update(FRANKENPHP_RESET_KERNEL='0' if warm else '1',FRANKENPHP_LOOP_MAX='10000',APP_RUNTIME='Symfony\\Component\\Runtime\\SymfonyRuntime')
    if S.get('official_octane'):
        env['SAKER_COMPARE_OCTANE']='1' if mode=='franken-worker-octane' else '0'
        if mode=='franken-worker-octane':
            env.update(APP_BASE_PATH='/app',MAX_REQUESTS='10000',OCTANE_SERVER='frankenphp')
    if mode.endswith('-pool'):env.update(S['pool'])
    base=['docker','run','-d','--name',N,'--network','host','--cpuset-cpus='+CPUS,'--memory=2g','--pids-limit=512',
          '-v',str(APP)+':/app']
    for k,v in env.items():base+=['-e',k+'='+str(v)]
    if mode.startswith('saker'):
        p=config/'saker.toml'
        p.write_text('[server]\nlisten="127.0.0.1:18080"\nphp_threads='+str(workers)+'\nmax_inflight=256\n[application]\nroot="/app"\npublic="'+PUBLIC+'"\n[php]\nini="/opt/phrunner/php.ini"\nentrypoints=["/index.php"]\npersistent='+str('native' in mode or 'callback' in mode).lower()+'\n')
        base+=['-v',str(BIN)+':/opt/phrunner:ro','-v',str(p)+':/etc/saker.toml:ro','saker-competitive-native','/opt/phrunner/phrunner','--config','/etc/saker.toml']
    elif mode in ('fpm','fpm-adapter'):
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
    (OUT/(label+'.log')).write_text(log)
    remove()
    return log
def probe(mode):
    seen=[]
    for case in S['probes']:
        seen.append(verify(case))
    check_db()
    a={x.get('autoload') for x in seen}; b={x.get('boot') for x in seen}
    assert None not in a,'missing autoload marker'
    persistent='native' in mode or 'worker' in mode or 'callback' in mode
    reused=len(a)==1 and (('warm' not in mode and mode!='franken-worker-octane') or (None not in b and len(b)==1))
    if mode=='franken-worker-symfony-local':
        reused=reused and None not in b and len(b)==len(seen)
    return dict(autoload_generations=len(a),boot_generations=len(b),reuse_validated=persistent and reused,classification=('persistent' if reused else 'recycled-fallback') if persistent else 'classic')
def snapshot():
    d=json.loads(out(['curl','-fsS','--max-time','10','--unix-socket','/var/run/docker.sock','http://localhost/containers/'+N+'/stats?stream=false&one-shot=true']))
    return int(d['cpu_stats']['cpu_usage']['total_usage']),int(d['memory_stats']['usage']),time.monotonic_ns()
def load(case,c,seconds,label):
    raw=out(['taskset','-c',CPUS,'wrk','-t'+str(min(c,4)),'-c'+str(c),'-d'+str(seconds)+'s','--timeout','10s','--latency','-s',str(ROOT/'benchmark-preflight/scripts/wrk.lua'),'http://127.0.0.1:'+str(PORT)+case['path'],'--',case.get('method','GET'),case['expected']])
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

# A fixture-only compatibility trampoline. Not an official framework worker adapter.
compat=APP/S.get('compat','compat.php')
original=compat.read_text()
needle='        if ($native_http) {\n            $callback();'
assert original.count(needle)==1
compat.write_text(original.replace(needle,'        if ($native_http) {\n            if (getenv("SAKER_COMPARE_FRANKEN_WORKER")==="1" && function_exists("frankenphp_handle_request")) {\n                while (frankenphp_handle_request($callback)) {}\n                return;\n            }\n            $callback();'))
try:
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
                    for case in S['probes']:verify(case)
                    check_db()
                    # Exercise alternating per-request canaries concurrently on the actual 4-worker runtime.
                    if S.get('callback'):
                        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                            list(executor.map(verify,S['probes']*8))
                    for case in S['workloads']:
                        verify(case)
                        for c in args.concurrency:
                            name=label+'-'+case['name']+'-c'+str(c)
                            load(case,c,2,name+'-warm')
                            cpu0,_,t0=snapshot()
                            row=load(case,c,args.seconds,name)
                            cpu1,ram,t1=snapshot()
                            assert cpu1>=cpu0 and t1>t0
                            verify(case);check_db()
                            batch.append(dict(runtime=mode,classification=states[mode]['classification'],round=rnd,endpoint=case['name'],concurrency=c,cpu_pct=(cpu1-cpu0)/(t1-t0)*100,ram_mib=ram/1048576,**row))
                    for case in S['probes']:verify(case)
                    if S.get('callback'):
                        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                            list(executor.map(verify,S['probes']*8))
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
            required=['fpm-adapter']
            assert all(states[m]['accepted'] and not states[m].get('timing_failed') for m in required),'adapter classic fallback failed'
            assert any(states[m]['accepted'] and not states[m].get('timing_failed') for m in CALLBACK_MODES),'no correct reusable callback adapter'
finally:
    compat.write_text(original)
    remove()
