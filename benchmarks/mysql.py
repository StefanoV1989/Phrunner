#!/usr/bin/env python3
"""Own HTTP/PDO/MySQL benchmark, direct and optionally persistent/proxy control.
Requires a disposable database and the three PHRUNNER_BENCH_* connection vars.
"""
import argparse,json,os,pathlib,signal,statistics,subprocess,sys,time,urllib.request
ROOT=pathlib.Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser()
p.add_argument('--binary',type=pathlib.Path,default=ROOT/'target/release/phrunner')
p.add_argument('--php',type=pathlib.Path,default=ROOT/'.build/php/bin/php')
p.add_argument('--output',type=pathlib.Path,help='separate report directory for profiling')
p.add_argument('--mode',choices=('direct','persistent','proxy','native','native-pg'),default='direct')
p.add_argument('--seed',action='store_true',help='recreate only phrunner_bench_* disposable tables')
p.add_argument('--proxy-pid',type=int,help='include separate proxy process CPU/RSS in totals')
p.add_argument('--db-port',type=int,default=13306,help='DB port for TCP diagnostic counters')
p.add_argument('--port',type=int,default=18083)
p.add_argument('--threads',type=int,default=4)
p.add_argument('--concurrency',default='1,10,25,50,100')
p.add_argument('--rounds',type=int,default=4)
p.add_argument('--duration',type=int,default=3,choices=range(1,121),metavar='SECONDS')
p.add_argument('--engine',choices=('mysql','postgres'),default='mysql')
a=p.parse_args()
if (a.mode=='native-pg' and a.engine!='postgres') or (a.mode in ('native','proxy') and a.engine!='mysql'): p.error('mode/engine mismatch')
env=dict(os.environ,PHRUNNER_BENCH_PERSISTENT='1' if a.mode=='persistent' else '0',PHP_INI_SCAN_DIR='')
for key in ('PHRUNNER_BENCH_DSN','PHRUNNER_BENCH_USER','PHRUNNER_BENCH_PASSWORD'):
    if key not in env: p.error(f'{key} required; use a disposable database')
# Never inherit proxy upstream credentials into the PHP worker environment.
for k in list(env):
    if a.mode!='native' and (k.startswith('PHRUNNER_PROXY_') or k in ('PHRUNNER_EXPERIMENTAL_MYSQL_PROXY','PHRUNNER_NATIVE_MYSQL')): env.pop(k)
if a.mode!='native-pg':
    env.pop('PHRUNNER_PG_POOL_DSN',None);env.pop('PHRUNNER_PG_POOL_SIZE',None)
app=ROOT/'applications/mysql-benchmark'
out=a.output.resolve() if a.output else ROOT/'benchmark-results'/a.engine/a.mode
out.mkdir(parents=True,exist_ok=True)
if a.seed:
    subprocess.run([str(a.php.resolve()),'-c',str(ROOT/'php.ini'),str(app/'seed.php')],env=dict(env,PHRUNNER_BENCH_SEED='disposable-only'),check=True,cwd=ROOT)
expected_user={'id':42,'name':'Author 42'}
expected_search=[{'id':i,'title':f'Post {i}','author':f'Author {(i-1)%100+1}'} for i in range(100,125)]
for name,value in [('user',expected_user),('search',expected_search)]:
    (out/f'{name}-expected.json').write_text(json.dumps(value,separators=(',',':')))
# Separate wrk clients can overlap at a sample boundary: closing the old
# sockets does not immediately release admitted jobs on the server.
connections=max(map(int,a.concurrency.split(',')))
inflight=max(128,2*connections+a.threads)
with (out/'server.log').open('wb') as log:
    server=subprocess.Popen([str(a.binary.resolve()),str(app),str(a.port),str(a.threads),str(inflight)],env=env,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
    base=f'http://127.0.0.1:{a.port}'
    try:
        for _ in range(100):
            if server.poll() is not None: raise RuntimeError('PHrunner exited; see server.log')
            try:
                with urllib.request.urlopen(base+'/health',timeout=2) as r:
                    if r.read()==b'{"ok":true}': break
            except OSError: time.sleep(.2)
        else: raise RuntimeError('DB fixture not ready')
        rows=['| Case | Concurrency | Median RPS | p95 ms | p99 ms | CPU cores | RSS MiB |','|---|---:|---:|---:|---:|---:|---:|']
        for name,method in [('user','GET'),('search','GET'),('crud','POST')]:
            args=[sys.executable,str(ROOT/'benchmarks/run.py'),'--url',base+'/'+name,'--label',name,'--output',str(out),'--concurrency',a.concurrency,'--pid',str(server.pid),'--method',method,'--db-port',str(a.db_port),'--rounds',str(a.rounds),'--duration',str(a.duration)]
            if a.proxy_pid:args+=['--pid',str(a.proxy_pid)]
            if name!='crud':args+=['--expected-file',str(out/f'{name}-expected.json')]
            subprocess.run(args,check=True,env=env,cwd=ROOT)
            samples=json.loads((out/f'{name}-samples.json').read_text())
            for c in map(int,a.concurrency.split(',')):
                group=[s for s in samples if s['c']==c]
                med=lambda k:statistics.median(s[k] for s in group)
                rows.append(f"| {name} | {c} | {med('rps'):.2f} | {med('p95_us')/1000:.3f} | {med('p99_us')/1000:.3f} | {med('cpu_cores'):.2f} | {med('rss_mib_end'):.1f} |")
        report=f'# PHrunner {a.engine}: {a.mode} ({a.duration}s per measured sample)\n\n'+'\n'.join(rows)+'\n'
        (out/'report.md').write_text(report)
        print(report)
        # All CRUD transactions should have committed with no remaining rows.
        subprocess.run([str(a.php.resolve()),'-c',str(ROOT/'php.ini'),'-r','require $argv[1]; if ((int)bench_db()->query("SELECT COUNT(*) FROM phrunner_bench_writes")->fetchColumn() !== 0) exit(1);',str(app/'connection.php')],env=env,cwd=ROOT,check=True)
    finally:
        if server.poll() is None: server.send_signal(signal.SIGINT)
        try:server.wait(timeout=15)
        except subprocess.TimeoutExpired:server.kill();server.wait()
        log.flush()
        from collections import Counter
        diagnostics=Counter(line.strip() for line in (out/'server.log').read_text(errors='replace').splitlines() if 'PHRUNNER_DB_ERROR ' in line)
        for line,count in diagnostics.most_common(20): print(f'{count} x {line}',flush=True)
    if server.returncode!=0: raise RuntimeError(f'PHrunner failed graceful shutdown: {server.returncode}')
    if a.mode=='native':
        import re
        stats=re.search(r'MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true',(out/'server.log').read_text(errors='replace'))
        if not stats or int(stats[2])==0: raise RuntimeError('Native benchmark missing verified pool reuse and drain')
        acquire=re.search(r'MYSQL_NATIVE_ACQUISITION ready=(\d+) slow=(\d+) batch_resets=(\d+)',(out/'server.log').read_text(errors='replace'))
        auth=re.search(r'MYSQL_NATIVE_DIRECT_AUTH authenticated=(\d+)',(out/'server.log').read_text(errors='replace'))
        if not acquire or not auth: raise RuntimeError('Native acquisition accounting missing')
        if env.get('PHRUNNER_NATIVE_LEGACY_HANDSHAKE')!='1':
            if int(acquire[1])+int(acquire[2])!=int(auth[1]): raise RuntimeError('Native acquisition accounting mismatch')
        if env.get('PHRUNNER_NATIVE_BATCH_RESET')=='1' and int(acquire[3])!=int(stats[3]): raise RuntimeError('Native batch reset accounting mismatch')
        if int(stats[4])!=0: raise RuntimeError('Native benchmark discarded backend sockets')
        physical=re.search(r'MYSQL_NATIVE_PHYSICAL leases=(\d+)',(out/'server.log').read_text(errors='replace'))
        if not physical or int(physical[1])!=(int(auth[1]) if env.get('PHRUNNER_NATIVE_PHYSICAL', '0' if env.get('PHRUNNER_NATIVE_LEGACY_HANDSHAKE')=='1' else '1')=='1' else 0): raise RuntimeError('Physical transport accounting mismatch')

    if a.mode=='native-pg':
        import re
        stats=re.search(r'POSTGRES_LIBPQ_POOL_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) saturated=(\d+) drained=true',(out/'server.log').read_text(errors='replace'))
        if not stats or int(stats[2])==0 or int(stats[4])!=0 or int(stats[5])!=0:
            raise RuntimeError('PostgreSQL benchmark requires verified reuse, clean reset/drain and no saturation or discards')
