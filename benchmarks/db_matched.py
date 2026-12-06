#!/usr/bin/env python3
"""Matched MySQL/PostgreSQL direct and native PDO sweep on one runner.
All endpoints, bodies, data size, worker budget and load-generator identical.
Each sample has its own server; two opposite-order passes per worker count.
"""
import json,os,pathlib,statistics,subprocess,sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'benchmark-results'/'db-matched';OUT.mkdir(parents=True,exist_ok=True)
PASSWORD='phrunner-ci-test-only'
COMMON=dict(os.environ,PHRUNNER_BENCH_USER='phrunner_ci',PHRUNNER_BENCH_PASSWORD=PASSWORD,PHP_INI_SCAN_DIR='')
def env_for(engine,mode,workers):
    env=dict(COMMON)
    for k in list(env):
        if k.startswith(('PHRUNNER_PROXY_','PHRUNNER_NATIVE_','PHRUNNER_PG_POOL_')) or k=='PHRUNNER_EXPERIMENTAL_MYSQL_PROXY':env.pop(k)
    if engine=='mysql':
        env['PHRUNNER_BENCH_DSN']='mysql:host=127.0.0.1;port=13306;dbname=phrunner_ci;charset=utf8mb4'
        if mode=='native':
            env.update(PHRUNNER_NATIVE_MYSQL='1',PHRUNNER_NATIVE_BATCH_RESET='1',
                PHRUNNER_PROXY_UPSTREAM='127.0.0.1:13306',PHRUNNER_PROXY_USER='phrunner_ci',
                PHRUNNER_PROXY_DB='phrunner_ci',PHRUNNER_PROXY_PASSWORD=PASSWORD,
                PHRUNNER_PROXY_UPSTREAM_PASSWORD=PASSWORD,PHRUNNER_PROXY_MAX=str(workers))
    else:
        env['PHRUNNER_BENCH_DSN']='pgsql:host=127.0.0.1;port=15432;dbname=phrunner_ci;sslmode=disable'
        if mode=='native-pg':
            env.update(PHRUNNER_PG_POOL_DSN='host=127.0.0.1 port=15432 dbname=phrunner_ci user=phrunner_ci password='+PASSWORD+' sslmode=disable connect_timeout=5',PHRUNNER_PG_POOL_SIZE=str(workers))
    return env
for engine in ('mysql','postgres'):
    env=env_for(engine,'direct',4)
    env.update(PHRUNNER_BENCH_SEED='disposable-only',PHRUNNER_BENCH_PERSISTENT='0')
    subprocess.run([str(ROOT/'.build/php/bin/php'),'-c',str(ROOT/'php.ini'),str(ROOT/'applications/mysql-benchmark/seed.php')],env=env,cwd=ROOT,check=True)
arms=[('mysql','direct'),('postgres','direct'),('mysql','native'),('postgres','native-pg')]
rows=[]
for w in (4,8,16,32):
    cs='1,10,25,50,100' if w==4 else '25,50,100'
    for n,order in enumerate((arms,list(reversed(arms))),1):
        for engine,mode in order:
            out=OUT/f'w{w}'/f'pass{n}'/f'{engine}-{mode}'
            subprocess.run([sys.executable,str(ROOT/'benchmarks/mysql.py'),'--engine',engine,'--mode',mode,
                '--db-port','13306' if engine=='mysql' else '15432','--threads',str(w),'--concurrency',cs,
                '--rounds','1','--duration','3','--output',str(out)],cwd=ROOT,env=env_for(engine,mode,w),check=True)
            for endpoint in ('user','search','crud'):
                for sample in json.loads((out/f'{endpoint}-samples.json').read_text()):
                    rows.append(dict(sample,workers=w,engine=engine,mode=mode,endpoint=endpoint,pass_number=n))
            (OUT/'samples.json').write_text(json.dumps(rows,indent=2))
lines=['# Matched database benchmark','',
       'Same runner and PHrunner binary; classic PHP, native prepared statements, same data and workload. Two opposite-order passes, three seconds per sample. PostgreSQL uses INSERT RETURNING instead of MySQL lastInsertId. DB engines have their own default cache/durability/settings; this is a fixture-specific comparison, not a universal engine ranking. CPU and RSS refer to the PHP runtime, not the database server.','',
       '| Workers | C | Endpoint | MySQL direct RPS | MySQL pool RPS | PG direct RPS | PG pool RPS | MySQL pool/direct | PG pool/direct | PG/MySQL pool |','|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|']
for w in (4,8,16,32):
    for c in ((1,10,25,50,100) if w==4 else (25,50,100)):
        for ep in ('user','search','crud'):
            values=[]
            for engine,mode in (('mysql','direct'),('mysql','native'),('postgres','direct'),('postgres','native-pg')):
                group=[r for r in rows if (r['workers'],r['c'],r['endpoint'],r['engine'],r['mode'])==(w,c,ep,engine,mode)]
                assert len(group)==2,group
                values.append(statistics.median(r['rps'] for r in group))
            a,b,d,e=values
            lines.append(f'| {w} | {c} | {ep} | {a:.2f} | {b:.2f} | {d:.2f} | {e:.2f} | {b/a:.3f}x | {e/d:.3f}x | {e/b:.3f}x |')
assert len(rows)==336,len(rows)
report='\n'.join(lines)+'\n'
(OUT/'report.md').write_text(report)
print(report,flush=True)
print('POSTGRES_MYSQL_MATCHED_BENCH_OK samples='+str(len(rows)),flush=True)
