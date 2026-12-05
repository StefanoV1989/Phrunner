#!/usr/bin/env python3
"""One job, one database, four runtime arms. Refuse invalid samples."""
import csv,json,os,pathlib,re,statistics,subprocess as sp,time,urllib.request,urllib.error
from itertools import product
ROOT=pathlib.Path.cwd()
OUT=ROOT/'results'
OUT.mkdir(exist_ok=True)
MODE=os.environ.get('MODE','quick')
assert MODE in ('smoke','quick','full')
VALIDATION_ONLY=os.environ.get('BENCH_VALIDATE_ONLY')=='1'
# Exact same two logical CPUs on public and private runners. DB, app and
# load generator share them, rather than assuming four dedicated CPUs.
CPU_SET='0,1,2,3'
RUNTIMES=('fpm','franken','rust','phrunner','phrunner-persistent')
ORDER=(tuple(range(len(RUNTIMES))),tuple(reversed(range(len(RUNTIMES)))))
EXPECTED={'ping':b'{"ok":true}','route':b'999999','middleware':b'{"ok":true}','user':b'{"ok":true,"id":1}','search':b'{"ok":true,"count":25}','crud':b'{"ok":true}'}
METHOD={s:('POST' if s=='crud' else 'GET') for s in EXPECTED}
rows=[]
def cmd(args,**kw):return sp.run(args,check=True,text=True,**kw)
def output(args):return sp.check_output(args,text=True)
def mysql(sql):
    return output(['docker','exec','bench-db','mysql','-uroot','-pbench-root-only','-N','-B','bench','-e',sql]).strip()
def url(s):return 'http://127.0.0.1:18080/'+('route/999999' if s=='route' else s)
def validate(s):
    with urllib.request.urlopen(urllib.request.Request(url(s),method=METHOD[s]),timeout=10) as r:
        b=r.read()
        assert r.status==200 and r.headers.get_content_type()=='application/json' and b==EXPECTED[s],(s,r.status,b[:500])
def start(runtime,native=True,profile=False):
    base=['docker','run','-d','--name','bench-app','--network','host','--cpuset-cpus='+CPU_SET,'--memory=2g','--pids-limit=512']
    mount=['-v',str(ROOT/'app')+':/app']
    if runtime in ('fpm','franken'):
        args=mount+['bench-'+runtime]
    elif runtime in ('phrunner','phrunner-persistent'):
        env={'PHRUNNER_NATIVE_MYSQL':'1','PHRUNNER_NATIVE_BATCH_RESET':'1','PHRUNNER_PROXY_UPSTREAM':'127.0.0.1:13306','PHRUNNER_PROXY_USER':'bench','PHRUNNER_PROXY_DB':'bench','PHRUNNER_PROXY_PASSWORD':'bench-ci-only','PHRUNNER_PROXY_UPSTREAM_PASSWORD':'bench-ci-only','PHRUNNER_PROXY_MAX':'8'}
        if runtime=='phrunner-persistent':
            env['PHRUNNER_EXPERIMENTAL_PERSISTENT_BOOTSTRAP']='bootstrap/phrunner.php'
        if not native:env={}
        if profile:env['PHRUNNER_SAPI_PROFILE']='1'
        args=mount+['-v',str(ROOT/'phrunner-bin')+':/opt/phrunner:ro','-v',str(ROOT/'docker/phrunner.toml')+':/etc/phrunner.toml:ro']+sum((['-e',f'{k}={v}'] for k,v in env.items()),[])+['bench-native','/opt/phrunner/phrunner','--config','/etc/phrunner.toml']
    else:
        env={'APP_ENV':'production','APP_DEBUG':'false','APP_KEY':'base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=','APP_URL':'http://127.0.0.1:18080','SERVER_HOST':'127.0.0.1','SERVER_PORT':'18080','DB_CONNECTION':'mysql','DATABASE_URL':'mysql://bench:bench-ci-only@127.0.0.1:13306/bench','SESSION_DRIVER':'memory','CACHE_STORE':'memory','LOG_CHANNEL':'stderr','LOG_LEVEL':'error','APP_BASE_PATH':'/app','TOKIO_WORKER_THREADS':'4','TZ':'UTC'}
        args=['-v',str(ROOT/'laravel-rust')+':/app','-w','/app']+sum((['-e',f'{k}={v}'] for k,v in env.items()),[])+['bench-native','/app/target/release/laravel-rust-skeleton']
    cmd(base+args)
    last=None
    for _ in range(60):
        state=output(['docker','inspect','-f','{{.State.Running}}','bench-app']).strip()
        if state!='true':raise RuntimeError(runtime+' stopped')
        try:validate('ping');return
        except (OSError,AssertionError) as e:last=e;time.sleep(.5)
    raise RuntimeError(f'{runtime} readiness failed: {last}')
def stop(label):
    sp.run(['docker','stop','-t','15','bench-app'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    p=sp.run(['docker','logs','bench-app'],stdout=sp.PIPE,stderr=sp.STDOUT,text=True)
    (OUT/f'{label}-server.log').write_text(p.stdout)
    if label.startswith('phrunner') and not label.endswith('-failed'):
        # Prove native physical transport actually used; a silently direct PDO
        # path would invalidate the PHrunner-native arm.
        stats=re.search(r'MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true',p.stdout)
        physical=re.search(r'MYSQL_NATIVE_PHYSICAL leases=(\d+)',p.stdout)
        if stats and physical:
            if not (int(stats[2])>0 and int(stats[4])==0 and int(physical[1])>0 and int(stats[1])+int(stats[2])==int(stats[3])):
                sp.run(['docker','rm','-f','bench-app'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
                raise RuntimeError('Native pool accounting mismatch: '+str(stats.groups()))
        elif not label.endswith('-failed'):
            sp.run(['docker','rm','-f','bench-app'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
            raise RuntimeError('PHrunner native transport not proven by shutdown stats')
    sp.run(['docker','rm','-f','bench-app'],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
def wrk(s,c,seconds,path):
    args=['taskset','-c',CPU_SET,'wrk','-t'+str(min(c,4)),'-c'+str(c),'-d'+str(seconds)+'s','--timeout','10s','--latency','-s',str(ROOT/'scripts/wrk.lua'),url(s),'--',METHOD[s],EXPECTED[s].decode()]
    with path.open('w') as f:cmd(args,stdout=f,stderr=sp.STDOUT,timeout=seconds+30)
    raw=path.read_text()
    m=re.search(r'BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)',raw)
    rate=re.search(r'Requests/sec:\s*([\d.]+)',raw)
    if not m or not rate or 'Socket errors:' in raw or re.search(r'Non-2xx or 3xx responses: [1-9]',raw):
        raise RuntimeError(f'invalid sample {path.name}: {raw}')
    n,checked,bad,d,p50,p95,p99=map(int,m.groups())
    assert n>0 and checked==n and bad==0,(path.name,m.groups())
    return dict(rps=float(rate[1]),requests=n,duration_us=d,p50_ms=p50/1000,p95_ms=p95/1000,p99_ms=p99/1000)
def cgroup_snapshot():
    # Docker Engine reports normalized counters for both cgroup v1 and v2.
    # Use one-shot cumulative statistics, not docker stats' sampled CPU %.
    # No dependency on host cgroup mount layout or memory.peak availability.
    raw=output(['curl','-fsS','--max-time','10','--unix-socket','/var/run/docker.sock',
                'http://localhost/containers/bench-app/stats?stream=false&one-shot=true'])
    data=json.loads(raw)
    cpu_ns=int(data['cpu_stats']['cpu_usage']['total_usage'])
    mem=int(data['memory_stats']['usage'])
    peak=data['memory_stats'].get('max_usage')
    assert cpu_ns>=0 and mem>0,(cpu_ns,mem)
    return cpu_ns,mem,int(peak) if peak is not None else None,time.monotonic_ns()
def assert_db():
    assert mysql('SELECT COUNT(*) FROM bench_writes')=='0','CRUD leaked rows'
    assert mysql('SELECT COUNT(*) FROM users')=='1000'
    assert mysql('SELECT COUNT(*) FROM users_roles')=='2000'
def run_arm(runtime,label,fn):
    failed=True
    try:
        start(runtime)
        fn()
        failed=False
    except BaseException:
        sp.run(['docker','logs','--tail','100','bench-app'],check=False)
        raise
    finally:stop(runtime+'-'+label+('-failed' if failed else ''))
def persistent_isolation():
    seen=set(); reused=False
    def probe(dirty=False):
        path='/__phrunner_probe'+('?dirty=1&secret=private-canary' if dirty else '')
        req=urllib.request.Request('http://127.0.0.1:18080'+path, data=b'private-body' if dirty else None, headers={'Authorization':'Bearer private-token','Content-Type':'application/octet-stream'} if dirty else {})
        with urllib.request.urlopen(req,timeout=10) as r:
            assert r.status==200
            boot=r.headers.get('X-PHrunner-Boot'); assert boot
            return boot,json.loads(r.read())
    for _ in range(24):
        boot,data=probe(True)
        assert data==dict(authorization='private-token',query='private-canary',body='private-body',probe=None,transaction=0),data
        assert_db()
        clean_boot,data=probe()
        assert data==dict(authorization=None,query=None,body='',probe=None,transaction=0),data
        reused |= boot==clean_boot or clean_boot in seen
        seen.update((boot,clean_boot))
    assert reused,'no persistent worker reuse observed'
    print('LARAVEL_PHRUNNER_ISOLATION_OK auth query body SQL session and rollback',flush=True)
def preflight():
    if runtime!='rust':
        with urllib.request.urlopen('http://127.0.0.1:18080/__jit_status',timeout=10) as r:
            jit=json.loads(r.read())
        print('JIT_STATUS',runtime,json.dumps(jit),flush=True)
        assert jit['enabled'] and jit['on'] and jit['buffer_size']>0, (runtime,jit)
    if runtime=='phrunner-persistent':persistent_isolation()
    for s in EXPECTED:
        validate(s)
    before,_,_,t0=cgroup_snapshot()
    for s in EXPECTED:
        wrk(s,2,1,OUT/f'{runtime}-smoke-{s}.txt')
    after,_,_,t1=cgroup_snapshot()
    assert after>before and t1>t0,'invalid Docker CPU accounting'
    assert_db()
if __name__=='__main__':
    assert_db()
    for runtime in RUNTIMES:
        run_arm(runtime,'smoke',preflight)
        print('SMOKE_OK',runtime,flush=True)
    print('ALL_RUNTIME_PREFLIGHTS_OK',flush=True)
    if MODE=='smoke':raise SystemExit(0)
    cases=list(product(EXPECTED,(25,) if MODE=='quick' else (1,10,25,50,100)))
    for rnd,order in enumerate(ORDER,1):
        for index in order:
            runtime=RUNTIMES[index]
            def timed():
                for s,c in cases:
                    name=f'r{rnd}-{runtime}-{s}-c{c}'
                    validate(s)
                    wrk(s,c,1,OUT/(name+'-warm.txt'))
                    a,_,_,t0=cgroup_snapshot()
                    result=wrk(s,c,1 if VALIDATION_ONLY else 3,OUT/(name+'.txt'))
                    b,mem,peak,t1=cgroup_snapshot()
                    assert b>=a and t1>t0,(a,b,t0,t1)
                    validate(s);assert_db()
                    row=dict(round=rnd,runtime=runtime,scenario=s,concurrency=c,**result,cpu_pct=(b-a)/(t1-t0)*100,memory_mib=mem/1048576,peak_mib=peak/1048576 if peak is not None else None)
                    rows.append(row)
                    with (OUT/'samples.csv').open('w',newline='') as f:
                        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
                    if not VALIDATION_ONLY:print(json.dumps(row),flush=True)
            run_arm(runtime,f'round{rnd}',timed)
    assert len(rows)==len(RUNTIMES)*len(ORDER)*len(cases)
    if VALIDATION_ONLY:
        # Exercise CSV, report construction and aggregation without publishing
        # comparative values in public logs or artifacts.
        print('ALL_TIMED_PATH_SAMPLES_OK',len(rows),flush=True)
    report=['# Matched Laravel runtime benchmark','',f'Mode: {MODE}; two opposite-order rounds; medians. All endpoint/body checks passed. CPU % is Docker cumulative CPU delta / monotonic wall time between snapshots; memory is raw cgroup usage at end (includes cache); peak optional if exposed by Docker. App, DB and generator share four logical CPUs; four wrk threads at C25. PHP arms use immutable OPcache (timestamp checks disabled). All PHP arms use tracing JIT with a 64 MiB buffer, checked via HTTP preflight. PHrunner classic and persistent use verified candidate 9a82927e with TCP_NODELAY and worker FFI scratch optimizations. Both use the identical ordinary Laravel app, as do FPM and FrankenPHP. The persistent arm calls the original Laravel HTTP kernel without Octane, using benchmark-specific cleanup. Unsupported multipart/cookies/streaming and arbitrary mutable application state are not production-ready. PHP patch and dependency versions in artifacts.','',
            '| Endpoint | C | Runtime | RPS | p95 ms | p99 ms | CPU % | RAM MiB | PHrunner/Rust |','|---|---:|---|---:|---:|---:|---:|---:|---:|']
    for s,c in cases:
        grouped={rt:[r for r in rows if (r['scenario'],r['concurrency'],r['runtime'])==(s,c,rt)] for rt in RUNTIMES}
        assert all(len(g)==len(ORDER) for g in grouped.values())
        def med(rt,key):return statistics.median(r[key] for r in grouped[rt])
        for rt in RUNTIMES:
            ratio=f"{med(rt,'rps')/med('rust','rps'):.3f}x" if rt.startswith('phrunner') else '—'
            report.append(f"| {s} | {c} | {rt} | {med(rt,'rps'):.2f} | {med(rt,'p95_ms'):.3f} | {med(rt,'p99_ms'):.3f} | {med(rt,'cpu_pct'):.1f} | {med(rt,'memory_mib'):.1f} | {ratio} |")
    text='\n'.join(report)+'\n'
    (OUT/'report.md').write_text(text)
    if VALIDATION_ONLY:
        assert (OUT/'report.md').stat().st_size>0
        print('REPORT_GENERATION_OK',flush=True)
    else:
        if os.environ.get('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:f.write(text)
        print(text,flush=True)
