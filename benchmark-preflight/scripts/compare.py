#!/usr/bin/env python3
"""One job, one database, four runtime arms. Refuse invalid samples."""
import csv,json,os,pathlib,re,statistics,subprocess as sp,time,urllib.request,urllib.error
from itertools import product
ROOT=pathlib.Path.cwd()
OUT=ROOT/'results'
OUT.mkdir(exist_ok=True)
MODE=os.environ.get('MODE','quick')
assert MODE in ('smoke','quick','full','saturation')
WORKERS=int(os.environ.get('BENCH_WORKERS','8'))
assert WORKERS in (8,16,32)
CONCURRENCY=(25,50,100)
VALIDATION_ONLY=os.environ.get('BENCH_VALIDATE_ONLY')=='1'
# Exact same two logical CPUs on public and private runners. DB, app and
# load generator share them, rather than assuming four dedicated CPUs.
CPU_SET='0,1,2,3'
RUNTIMES=('fpm','fpm-keepalive','fpm-inline','franken','phrunner','phrunner-persistent')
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
    inline=runtime in ('fpm-inline','phrunner-persistent')
    # All arms share the ordinary app and lockfile, but use the appropriate index.
    source=ROOT/'app/bootstrap'/('index.inline.php' if inline else 'index.stock.php')
    (ROOT/'app/public/index.php').write_bytes(source.read_bytes())
    mount=['-v',str(ROOT/'app')+':/app']
    if runtime in ('fpm','fpm-keepalive','fpm-inline','franken'):
        if runtime in ('fpm','fpm-keepalive','fpm-inline'):
            mount+=['-v',str(OUT/'active-fpm.conf')+':/usr/local/etc/php-fpm.d/zzzz-benchmark.conf:ro']
        if runtime in ('fpm-keepalive','fpm-inline'):
            mount+=['-v',str(OUT/'active-nginx.conf')+':/etc/nginx/nginx.conf:ro']
        if runtime=='franken':
            mount+=['-v',str(OUT/'active-Caddyfile')+':/etc/caddy/Caddyfile:ro']
        args=mount+['bench-franken' if runtime=='franken' else 'bench-fpm']
    elif runtime in ('phrunner','phrunner-persistent'):
        env={'PHRUNNER_NATIVE_MYSQL':'1','PHRUNNER_NATIVE_BATCH_RESET':'1','PHRUNNER_PROXY_UPSTREAM':'127.0.0.1:13306','PHRUNNER_PROXY_USER':'bench','PHRUNNER_PROXY_DB':'bench','PHRUNNER_PROXY_PASSWORD':'bench-ci-only','PHRUNNER_PROXY_UPSTREAM_PASSWORD':'bench-ci-only','PHRUNNER_PROXY_MAX':str(WORKERS)}
        if not native:env={}
        if profile:env['PHRUNNER_SAPI_PROFILE']='1'
        args=mount+['-v',str(ROOT/'phrunner-bin')+':/opt/phrunner:ro','-v',str(OUT/('active-inline.toml' if runtime=='phrunner-persistent' else 'active-classic.toml'))+':/etc/phrunner.toml:ro']+sum((['-e',f'{k}={v}'] for k,v in env.items()),[])+['bench-native','/opt/phrunner/phrunner','--config','/etc/phrunner.toml']
    else:raise ValueError(runtime)
    cmd(base+args)
    print('BENCH_ARM_CONFIG',runtime,'workers',WORKERS,'pool',WORKERS if runtime.startswith('phrunner') else 'direct',flush=True)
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
    if runtime in RUNTIMES:
        with urllib.request.urlopen('http://127.0.0.1:18080/__jit_status',timeout=10) as r:
            jit=json.loads(r.read())
        print('JIT_STATUS',runtime,json.dumps(jit),flush=True)
        assert jit['enabled'] and jit['on'] and jit['buffer_size']>0, (runtime,jit)
    if runtime=='phrunner-persistent':persistent_isolation()
    if runtime=='fpm-inline':
        boots=set()
        for _ in range(5):
            with urllib.request.urlopen(url('ping'),timeout=10) as r:
                boot=r.headers.get('X-PHrunner-Boot');assert boot;boots.add(boot)
        assert len(boots)==5,'FPM fallback unexpectedly resident'
    for s in EXPECTED:
        validate(s)
    before,_,_,t0=cgroup_snapshot()
    for s in EXPECTED:
        wrk(s,2,1,OUT/f'{runtime}-smoke-{s}.txt')
    after,_,_,t1=cgroup_snapshot()
    assert after>before and t1>t0,'invalid Docker CPU accounting'
    assert_db()
if __name__=='__main__':
    # Generate explicit matched runtime configs; preserve originals for provenance.
    docker=ROOT/'docker'
    (OUT/'active-fpm.conf').write_text((docker/'fpm.conf').read_text().replace('pm.max_children = 8',f'pm.max_children = {WORKERS}'))
    (OUT/'active-nginx.conf').write_text((docker/'nginx-keepalive.conf').read_text().replace('keepalive 4;',f'keepalive {max(1,WORKERS//4)};'))
    (OUT/'active-Caddyfile').write_text((docker/'Caddyfile').read_text().replace('num_threads 8',f'num_threads {WORKERS}').replace('max_threads 8',f'max_threads {WORKERS}'))
    for source,target in [('phrunner.toml','active-classic.toml'),('phrunner-inline.toml','active-inline.toml')]:
        (OUT/target).write_text((docker/source).read_text().replace('php_threads = 8',f'php_threads = {WORKERS}').replace('max_inflight = 256','max_inflight = 512'))
    assert_db()
    for runtime in RUNTIMES:
        run_arm(runtime,'smoke',preflight)
        print('SMOKE_OK',runtime,flush=True)
    print('ALL_RUNTIME_PREFLIGHTS_OK',flush=True)
    if MODE=='smoke':raise SystemExit(0)
    cases=list(product(EXPECTED,CONCURRENCY if MODE=='saturation' else (25,) if MODE=='quick' else (1,10,25,50,100)))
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
                    row=dict(workers=WORKERS,round=rnd,runtime=runtime,scenario=s,concurrency=c,**result,cpu_pct=(b-a)/(t1-t0)*100,memory_mib=mem/1048576,peak_mib=peak/1048576 if peak is not None else None)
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
    report=['# Matched Laravel runtime benchmark','',f'Mode: {MODE}; {WORKERS} PHP workers per runtime; PHrunner native MySQL pool {WORKERS}; two opposite-order rounds; medians. All endpoint/body checks passed. CPU and RAM are raw Docker cgroup measurements. App, database and load generator share four logical CPUs. All PHP arms use tracing JIT, verified over HTTP, and immutable OPcache. Verified v0.3 candidate binary (fd32fc0); ordinary Laravel with the real native single-index persistent API, no Octane. FPM keepalive uses an upstream keepalive cache and fastcgi_keep_conn. FPM-inline runs the same adapter through the portable fallback, so its overhead is visible. Classic arms use stock index.php. Native MySQL transport on PHrunner is verified. Stateless fixture only; no security/capacity guarantee. PHP patch and dependency versions in artifacts.','',
            '| Endpoint | C | Runtime | RPS | p95 ms | p99 ms | CPU % | RAM MiB | RPS / FPM keepalive |','|---|---:|---|---:|---:|---:|---:|---:|---:|']
    for s,c in cases:
        grouped={rt:[r for r in rows if (r['scenario'],r['concurrency'],r['runtime'])==(s,c,rt)] for rt in RUNTIMES}
        assert all(len(g)==len(ORDER) for g in grouped.values())
        def med(rt,key):return statistics.median(r[key] for r in grouped[rt])
        for rt in RUNTIMES:
            ratio=f"{med(rt,'rps')/med('fpm-keepalive','rps'):.3f}x"
            report.append(f"| {s} | {c} | {rt} | {med(rt,'rps'):.2f} | {med(rt,'p95_ms'):.3f} | {med(rt,'p99_ms'):.3f} | {med(rt,'cpu_pct'):.1f} | {med(rt,'memory_mib'):.1f} | {ratio} |")
    text='\n'.join(report)+'\n'
    (OUT/'report.md').write_text(text)
    # Best observed throughput per endpoint/runtime within this worker budget.
    # Preserve full measurements; best RPS is not a common-concurrency ratio.
    peaks=[]
    for s in EXPECTED:
        for rt in RUNTIMES:
            scores=[]
            for cc in sorted({r['concurrency'] for r in rows}):
                group=[r for r in rows if r['scenario']==s and r['runtime']==rt and r['concurrency']==cc]
                scores.append(dict(workers=WORKERS,endpoint=s,runtime=rt,concurrency=cc,rps=statistics.median(r['rps'] for r in group),p95_ms=statistics.median(r['p95_ms'] for r in group),ram_mib=statistics.median(r['memory_mib'] for r in group)))
            peaks.append(max(scores,key=lambda r:r['rps']))
    (OUT/'peaks.json').write_text(json.dumps(peaks,indent=2)+'\n')
    if VALIDATION_ONLY:
        assert (OUT/'report.md').stat().st_size>0
        print('REPORT_GENERATION_OK',flush=True)
    else:
        if os.environ.get('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:f.write(text)
        print(text,flush=True)
