#!/usr/bin/env python3
import concurrent.futures as cf, hashlib,http.client,json,os,pathlib,shutil,signal,subprocess,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[2];HERE=pathlib.Path(__file__).resolve().parent
OUT=ROOT/'isekai-db-results';OUT.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as d:
    base=pathlib.Path(d);app=base/'app';(app/'public').mkdir(parents=True)
    shutil.copy(HERE/'index.php',app/'public/index.php');shutil.copy(ROOT/'compat/phrunner.php',app/'compat.php')
    (app/'.phrunner-generation').write_text('one')
    for threads in (1,4):
        cfg=base/'test.toml';cfg.write_text(f'[server]\nlisten="127.0.0.1:18197"\nphp_threads={threads}\nmax_inflight=128\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ROOT/"php.ini"))}\npersistent=true\n')
        env=dict(os.environ,SAKER_EXPERIMENTAL_ISEKAI_IO='1',SAKER_EXPERIMENTAL_ISEKAI_MYSQL_URL='mysql://isekai:isekai-ci-password@127.0.0.1:3306/isekai',SAKER_EXPERIMENTAL_ISEKAI_PG_ADDR='127.0.0.1:5432',SAKER_EXPERIMENTAL_ISEKAI_PG_USER='isekai',SAKER_EXPERIMENTAL_ISEKAI_PG_PASSWORD='isekai-ci-password',SAKER_EXPERIMENTAL_ISEKAI_PG_DATABASE='isekai')
        with (OUT/f'{threads}.log').open('w') as log:
            proc=subprocess.Popen([str(ROOT/'target/release/phrunner'),'--config',str(cfg)],env=env,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            def req(i,engine,mode):
                token=f'r-{i}';body=token.encode();auth='Bearer '+token
                conn=http.client.HTTPConnection('127.0.0.1',18197,timeout=30);start=time.monotonic()
                try:
                    conn.request('POST',f'/?id={token}&engine={engine}&mode={mode}',body=body,headers={'Authorization':auth})
                    r=conn.getresponse();raw=r.read();assert r.status==200,(r.status,raw[:300])
                    v=json.loads(raw);assert v['id']==token and v['auth']==auth and v['body']==hashlib.sha256(body).hexdigest() and v['sum']==(11 if mode in ('canary','abandon') else 396),v
                    return (time.monotonic()-start,v['boot'])
                finally:conn.close()
            try:
                for _ in range(100):
                    assert proc.poll() is None
                    try:req('ready',1,'async');break
                    except OSError:time.sleep(.1)
                else:raise RuntimeError('startup')
                for engine in (1,2):
                    for i in range(16):
                        req(f'canary-{i}',engine,'canary');req(f'abandon-{i}',engine,'abandon');req(f'clean-{i}',engine,'batch')
                    print(f'SAKER_ISEKAI_TRANSACTION_RECYCLE_OK engine={engine} threads={threads}',flush=True)
                for repeat in range(2):
                    modes=['sync','async','batch2','batch'] if repeat==0 else ['batch','batch2','async','sync']
                    for engine in (1,2):
                        for mode in modes:
                            for concurrency in (1,16,64):
                                count=64;start=time.monotonic()
                                with cf.ThreadPoolExecutor(max_workers=concurrency) as pool:
                                    values=list(pool.map(lambda i:req(f'{repeat}-{engine}-{mode}-{concurrency}-{i}',engine,mode),range(count)))
                                wall=time.monotonic()-start;lat=sorted(v[0]*1000 for v in values)
                                print(json.dumps(dict(threads=threads,engine=engine,mode=mode,concurrency=concurrency,repeat=repeat,requests=count,queries=count*8,rps=count/wall,p99_ms=lat[-1],leases_per_request={'sync':1,'async':8,'batch2':2,'batch':1}[mode],boots=len(set(v[1] for v in values)))),flush=True)
            finally:
                if proc.poll() is None:proc.send_signal(signal.SIGINT)
                try:proc.wait(timeout=20)
                except subprocess.TimeoutExpired:proc.kill();proc.wait();raise
            assert proc.returncode==0,proc.returncode
print('SAKER_ISEKAI_DB_CONTEXT_OK',flush=True)
