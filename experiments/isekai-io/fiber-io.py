#!/usr/bin/env python3
import concurrent.futures as cf,hashlib,http.client,json,os,pathlib,shutil,signal,subprocess,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[2];HERE=pathlib.Path(__file__).resolve().parent
OUT=ROOT/'isekai-io-results';OUT.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as d:
    base=pathlib.Path(d);app=base/'app';(app/'public').mkdir(parents=True)
    shutil.copy(HERE/'fiber-io.php',app/'public/index.php');shutil.copy(ROOT/'compat/phrunner.php',app/'compat.php')
    (app/'.phrunner-generation').write_text('one')
    with (OUT/'fiber-io-upstream.log').open('w') as upstreamlog:
        upstream=subprocess.Popen(['python3','-u',str(HERE/'server.py')],stdout=subprocess.PIPE,stderr=upstreamlog,text=True)
        try:
            port=int(upstream.stdout.readline())
            for threads in (1,4):
                cfg=base/'test.toml';cfg.write_text(f'[server]\nlisten="127.0.0.1:18197"\nphp_threads={threads}\nmax_inflight=128\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ROOT/"php.ini"))}\npersistent=true\n')
                env=dict(os.environ,SAKER_EXPERIMENTAL_ISEKAI_IO='1',SAKER_FIBER_FIXTURE_PORT=str(port))
                with (OUT/f'fiber-io-{threads}.log').open('w') as log:
                    proc=subprocess.Popen([str(ROOT/'target/release/phrunner'),'--config',str(cfg)],env=env,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
                    def req(i,mode):
                        token=f'r-{i}';auth='Bearer '+token;body=token.encode()
                        conn=http.client.HTTPConnection('127.0.0.1',18197,timeout=30)
                        try:
                            conn.request('POST',f'/?id={token}&mode={mode}',body=body,headers={'Authorization':auth})
                            r=conn.getresponse();raw=r.read();assert r.status==200,(r.status,raw[:300])
                            v=json.loads(raw)
                            assert v['id']==token and v['auth']==auth and v['body']==hashlib.sha256(body).hexdigest() and v['count']==32 and v['mode']==mode,v
                            assert len(v['tickets'])==(64 if mode=='ready' else 48),v
                            return v
                        finally:conn.close()
                    try:
                        for _ in range(100):
                            assert proc.poll() is None
                            try:ready=req('ready','ready');break
                            except OSError:time.sleep(.1)
                        else:raise RuntimeError('startup')
                        tickets=set(ready['tickets']);boots={ready['boot']}
                        for mode in ('ready','mixed'):
                            start=time.monotonic()
                            with cf.ThreadPoolExecutor(max_workers=16) as pool:
                                for v in pool.map(lambda i:req(f'{mode}-{i}',mode),range(64)):
                                    assert not tickets.intersection(v['tickets'])
                                    tickets.update(v['tickets']);boots.add(v['boot'])
                            elapsed=time.monotonic()-start
                            print(json.dumps(dict(threads=threads,mode=mode,requests=64,fibers=64*32,rps=64/elapsed,tickets=len(tickets),boots=len(boots))),flush=True)
                        assert len(boots)<=threads,boots
                    finally:
                        if proc.poll() is None:proc.send_signal(signal.SIGINT)
                        try:proc.wait(timeout=20)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait();raise
                    assert proc.returncode==0,proc.returncode
        finally:upstream.terminate();upstream.wait(timeout=5)
print('SAKER_ISEKAI_FIBER_IO_OK',flush=True)
