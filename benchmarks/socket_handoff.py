#!/usr/bin/env python3
"""Matched direct-origin vs native edge overhead, one exact PHrunner binary.
Disposable loopback databases only. HTTP/1.1 plaintext, classic PHP, no response cache.
"""
import json, os, pathlib, re, shutil, signal, socket, statistics, subprocess, sys, tempfile, time, urllib.request

ROOT=pathlib.Path(__file__).resolve().parents[1]
BIN=ROOT/'target/release/phrunner'
MASTER=ROOT/'target/master/release/phrunner-master'
PHP=ROOT/'.build/php/bin/php'
OUT=ROOT/'benchmark-results/socket-handoff'
OUT.mkdir(parents=True,exist_ok=True)
PASSWORD='phrunner-ci-test-only'
ORIGIN=18131
EDGE=18132
cases=(('ping','GET'),('user','GET'),('search','GET'),('crud','POST'))
expected={'ping':{'ok':True},'user':{'id':42,'name':'Author 42'},'search':[{'id':i,'title':f'Post {i}','author':f'Author {(i-1)%100+1}'} for i in range(100,125)],'crud':{'ok':True}}
for k,v in expected.items():
    (OUT/f'{k}-expected.json').write_text(json.dumps(v,separators=(',',':')))
def env_for(engine,w):
    env=dict(os.environ)
    for k in list(env):
        if k.startswith(('PHRUNNER_PROXY_','PHRUNNER_NATIVE_','PHRUNNER_PG_POOL_','PHRUNNER_EXPERIMENTAL_','PHRUNNER_SAPI_PROFILE','PHRUNNER_BENCH_')):env.pop(k)
    env.update(PHRUNNER_BENCH_USER='phrunner_ci',PHRUNNER_BENCH_PASSWORD=PASSWORD,PHRUNNER_BENCH_PERSISTENT='0',PHP_INI_SCAN_DIR='')
    if engine=='mysql':
        env.update(PHRUNNER_BENCH_DSN='mysql:host=127.0.0.1;port=13306;dbname=phrunner_ci;charset=utf8mb4',
            PHRUNNER_NATIVE_MYSQL='1',PHRUNNER_NATIVE_BATCH_RESET='1',PHRUNNER_PROXY_UPSTREAM='127.0.0.1:13306',
            PHRUNNER_PROXY_USER='phrunner_ci',PHRUNNER_PROXY_DB='phrunner_ci',PHRUNNER_PROXY_PASSWORD=PASSWORD,
            PHRUNNER_PROXY_UPSTREAM_PASSWORD=PASSWORD,PHRUNNER_PROXY_MAX=str(w))
    else:
        env.update(PHRUNNER_BENCH_DSN='pgsql:host=127.0.0.1;port=15432;dbname=phrunner_ci;sslmode=disable',
            PHRUNNER_PG_POOL_DSN='host=127.0.0.1 port=15432 dbname=phrunner_ci user=phrunner_ci password='+PASSWORD+' sslmode=disable connect_timeout=5',PHRUNNER_PG_POOL_SIZE=str(w))
    return env
def spawn(args,env,log,pass_fds=(),binary=BIN):
    with log.open('wb') as f:
        return subprocess.Popen([str(binary),*args],env=env,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,pass_fds=pass_fds)
def stop(p):
    if p.poll() is None:p.send_signal(signal.SIGTERM)
    try:p.wait(timeout=35)
    except subprocess.TimeoutExpired:p.kill();p.wait()
    if p.returncode!=0:raise RuntimeError(f'process {p.pid} exit {p.returncode}')
def ready(port,p):
    for _ in range(100):
        if p.poll() is not None:raise RuntimeError('server exited before readiness')
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/health',timeout=2) as r:
                if r.status==200 and r.read()==b'{"ok":true}':return
        except OSError:pass
        time.sleep(.1)
    raise RuntimeError('server not ready')
def pool_gate(engine,log):
    s=log.read_text(errors='replace')
    if 'PHRUNNER_DB_ERROR ' in s:raise RuntimeError('DB errors in origin log')
    if engine=='mysql':
        m=re.search(r'MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true',s)
        assert m and int(m[2])>0 and int(m[4])==0,m
    else:
        m=re.search(r'POSTGRES_LIBPQ_POOL_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) saturated=(\d+) drained=true',s)
        assert m and int(m[2])>0 and int(m[4])==0 and int(m[5])==0,m
rows=[]
with tempfile.TemporaryDirectory(prefix='phrunner-edge-bench-') as tmp:
    base=pathlib.Path(tmp); app=base/'app'
    shutil.copytree(ROOT/'applications/mysql-benchmark',app)
    index=app/'public/index.php'
    s=index.read_text()
    needle="$path=parse_url($_SERVER['REQUEST_URI'],PHP_URL_PATH);"
    assert s.count(needle)==1
    index.write_text(s.replace(needle,needle+"\nif ($path === '/ping') { echo '{\"ok\":true}'; return; }",1))
    cfg=base/'origin.toml';edge_cfg=base/'edge.toml'
    edge_cfg.write_text(f'listen="127.0.0.1:{EDGE}"\nmax_inflight=128\nmax_buffered_mib=3072\n[[sites]]\nhosts=["127.0.0.1"]\nupstream="127.0.0.1:{ORIGIN}"\n')
    for engine in ('mysql','postgres'):
        seed=env_for(engine,4)
        seed.update(PHRUNNER_BENCH_SEED='disposable-only')
        subprocess.run([str(PHP),'-c',str(ROOT/'php.ini'),str(app/'seed.php')],env=seed,cwd=ROOT,check=True)
        for w in (16,):
            cs='1,25,50'
            cfg.write_text(f'[server]\nlisten="127.0.0.1:{ORIGIN}"\nphp_threads={w}\nmax_inflight=128\nhosts=["127.0.0.1"]\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ROOT/"php.ini"))}\n')
            env=env_for(engine,w)
            for rnd,order in enumerate((('direct','edge','handoff'),('handoff','edge','direct')),1):
                for mode in order:
                    dest=OUT/engine/f'w{w}'/f'pass{rnd}'/mode;dest.mkdir(parents=True,exist_ok=True)
                    edge=None
                    a=b=None
                    origin=None
                    try:
                        port=ORIGIN
                        clean={k:v for k,v in os.environ.items() if not k.startswith('PHRUNNER_')}
                        if mode=='handoff':
                            a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
                            origin=spawn(['--handoff-fd',str(b.fileno()),'--config',str(cfg)],env,dest/'origin.log',(b.fileno(),))
                            b.close()
                            for _ in range(200):
                                if origin.poll() is not None:raise RuntimeError((dest/'origin.log').read_text())
                                if 'PHRUNNER_HANDOFF_WORKER_READY' in (dest/'origin.log').read_text():break
                                time.sleep(.05)
                            else:raise RuntimeError('worker readiness')
                            edge=spawn(['handoff-dispatch',f'127.0.0.1:{ORIGIN}',f'127.0.0.1={a.fileno()}'],clean,dest/'edge.log',(a.fileno(),),binary=MASTER)
                            a.close()
                            ready(ORIGIN,edge)
                        else:
                            origin=spawn(['--config',str(cfg)],env,dest/'origin.log')
                            ready(ORIGIN,origin)
                            if mode=='edge':
                                edge=spawn(['serve','--config',str(edge_cfg)],clean,dest/'edge.log')
                                ready(EDGE,edge);port=EDGE
                        for name,method in cases+(('ping-close','GET'),):
                            args=[sys.executable,str(ROOT/'benchmarks/run.py'),'--url',f'http://127.0.0.1:{port}/{name.removesuffix("-close")}',
                                '--label',name,'--output',str(dest),'--concurrency',cs,'--rounds','1','--duration','5',
                                '--method',method,'--expected-file',str(OUT/f'{name.removesuffix("-close")}-expected.json'),'--pid',str(origin.pid),
                                '--db-port','13306' if engine=='mysql' else '15432']
                            if edge:args+=['--pid',str(edge.pid)]
                            if name=='ping-close':args+=['--connection-close']
                            subprocess.run(args,cwd=ROOT,env=env,check=True)
                            for sample in json.loads((dest/f'{name}-samples.json').read_text()):
                                rows.append(dict(sample,engine=engine,workers=w,pass_number=rnd,mode=mode,endpoint=name))
                            (OUT/'samples.json').write_text(json.dumps(rows,indent=2))
                        subprocess.run([str(PHP),'-c',str(ROOT/'php.ini'),'-r','require $argv[1]; if ((int)bench_db()->query("SELECT COUNT(*) FROM phrunner_bench_writes")->fetchColumn() !== 0) exit(1);',str(app/'connection.php')],env=env,cwd=ROOT,check=True)
                    finally:
                        try:
                            if edge:stop(edge)
                        finally:
                            if a:a.close()
                            if b:b.close()
                            if origin:stop(origin)
                    pool_gate(engine,dest/'origin.log')
assert len(rows)==180,len(rows)
lines=['# Socket handoff: direct vs HTTP edge vs connection transfer','',
       'Same PHP worker binary and runner; handoff uses independent PHP-free master, 16 PHP workers, two opposite-order passes. Handoff transfers original TCP descriptor using private inherited Unix datagram pairs, only on connection establishment. Ping-close requests use Connection: close; other cases use keepalive. No response cache, real SQL, plaintext loopback. CPU/RSS include edge and origin. No TLS, public traffic, different PHP versions, supervisor or cross-UID claims.','',
       '| DB | C | Endpoint | Direct RPS | Baseline RPS | Handoff RPS | Handoff vs direct % | Direct p95 ms | Baseline p95 ms | Handoff p95 ms | Baseline p99 ms | Handoff p99 ms | Baseline CPU | Handoff CPU | Baseline RSS MiB | Handoff RSS MiB |','|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
for engine in ('mysql','postgres'):
    for c in (1,25,50):
        for ep,_ in cases+(('ping-close','GET'),):
            groups=[[x for x in rows if (x['engine'],x['workers'],x['c'],x['endpoint'],x['mode'])==(engine,16,c,ep,mode)] for mode in ('direct','edge','handoff')]
            assert all(len(g)==2 and {x['pass_number'] for x in g}=={1,2} for g in groups)
            a,b,d=[{k:statistics.median(x[k] for x in g) for k in ('rps','p95_us','p99_us','cpu_cores','rss_mib_end')} for g in groups]
            lines.append(f"| {engine} | {c} | {ep} | {a['rps']:.2f} | {b['rps']:.2f} | {d['rps']:.2f} | {(d['rps']/a['rps']-1)*100:.2f} | {a['p95_us']/1000:.3f} | {b['p95_us']/1000:.3f} | {d['p95_us']/1000:.3f} | {b['p99_us']/1000:.3f} | {d['p99_us']/1000:.3f} | {b['cpu_cores']:.2f} | {d['cpu_cores']:.2f} | {b['rss_mib_end']:.1f} | {d['rss_mib_end']:.1f} |")
report='\n'.join(lines)+'\n'
(OUT/'report.md').write_text(report)
print(report,flush=True)
print('PHRUNNER_HANDOFF_BENCH_OK samples='+str(len(rows)),flush=True)
