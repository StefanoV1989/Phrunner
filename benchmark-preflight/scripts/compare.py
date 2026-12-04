#!/usr/bin/env python3
"""One job, one database, four runtime arms. Refuse invalid samples."""
import csv,json,os,pathlib,re,statistics,subprocess as sp,time,urllib.request,urllib.error
from itertools import product
ROOT=pathlib.Path.cwd()
OUT=ROOT/'results'
OUT.mkdir(exist_ok=True)
MODE=os.environ.get('MODE','quick')
assert MODE in ('smoke','quick','full')
RUNTIMES=('fpm','franken','rust','phrunner')
ORDER=((0,1,3,2),(1,2,0,3),(2,3,1,0),(3,0,2,1))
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
def start(runtime):
    base=['docker','run','-d','--name','bench-app','--network','host','--cpuset-cpus=0,1','--memory=2g','--pids-limit=512']
    mount=['-v',str(ROOT/'app')+':/app']
    if runtime in ('fpm','franken'):
        args=mount+['bench-'+runtime]
    elif runtime=='phrunner':
        env={'PHRUNNER_NATIVE_MYSQL':'1','PHRUNNER_NATIVE_BATCH_RESET':'1','PHRUNNER_PROXY_UPSTREAM':'127.0.0.1:13306','PHRUNNER_PROXY_USER':'bench','PHRUNNER_PROXY_DB':'bench','PHRUNNER_PROXY_PASSWORD':'bench-ci-only','PHRUNNER_PROXY_UPSTREAM_PASSWORD':'bench-ci-only','PHRUNNER_PROXY_MAX':'8'}
        args=mount+['-v',str(ROOT/'phrunner-bin')+':/opt/phrunner:ro','-v',str(ROOT/'docker/phrunner.toml')+':/etc/phrunner.toml:ro']+sum((['-e',f'{k}={v}'] for k,v in env.items()),[])+['bench-native','/opt/phrunner/phrunner','--config','/etc/phrunner.toml']
    else:
        env={'APP_ENV':'production','APP_DEBUG':'false','APP_KEY':'base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=','APP_URL':'http://127.0.0.1:18080','SERVER_HOST':'127.0.0.1','SERVER_PORT':'18080','DB_CONNECTION':'mysql','DATABASE_URL':'mysql://bench:bench-ci-only@127.0.0.1:13306/bench','SESSION_DRIVER':'memory','CACHE_STORE':'memory','LOG_CHANNEL':'stderr','LOG_LEVEL':'error','APP_BASE_PATH':'/app','TOKIO_WORKER_THREADS':'2','TZ':'UTC'}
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
    args=['taskset','-c','3','wrk','-t1','-c'+str(c),'-d'+str(seconds)+'s','--timeout','10s','--latency','-s',str(ROOT/'scripts/wrk.lua'),url(s),'--',METHOD[s],EXPECTED[s].decode()]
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
    pid=int(output(['docker','inspect','-f','{{.State.Pid}}','bench-app']).strip())
    line=next(s for s in pathlib.Path(f'/proc/{pid}/cgroup').read_text().splitlines() if s.startswith('0::'))
    path=pathlib.Path('/sys/fs/cgroup')/line.split('::',1)[1].lstrip('/')
    cpu=dict(x.split() for x in (path/'cpu.stat').read_text().splitlines())
    return int(cpu['usage_usec']),int((path/'memory.current').read_text()),int((path/'memory.peak').read_text())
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
def preflight():
    for s in EXPECTED:
        validate(s)
    for s in EXPECTED:
        wrk(s,2,1,OUT/f'{runtime}-smoke-{s}.txt')
    assert_db()
assert_db()
for runtime in RUNTIMES:
    run_arm(runtime,'smoke',preflight)
    print('SMOKE_OK',runtime,flush=True)
print('ALL_RUNTIME_PREFLIGHTS_OK',flush=True)
raise SystemExit(0)
