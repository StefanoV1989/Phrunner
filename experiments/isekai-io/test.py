#!/usr/bin/env python3
import concurrent.futures as cf, hashlib, http.client, json, os, pathlib, shutil, signal, subprocess, tempfile, time
ROOT=pathlib.Path(__file__).resolve().parents[2];HERE=pathlib.Path(__file__).resolve().parent
OUT=ROOT/'isekai-io-results';OUT.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as d:
    base=pathlib.Path(d);app=base/'app';(app/'public').mkdir(parents=True)
    shutil.copy(HERE/'index.php',app/'public/index.php');shutil.copy(ROOT/'compat/phrunner.php',app/'compat.php')
    (app/'.phrunner-generation').write_text('one')
    with (OUT/'upstream.log').open('w') as upstreamlog:
        upstream=subprocess.Popen(['python3','-u',str(HERE/'server.py')],stdout=subprocess.PIPE,stderr=upstreamlog,text=True)
        try:
            port=int(upstream.stdout.readline())
            for threads in (1,4):
                cfg=base/'test.toml';cfg.write_text(f'[server]\nlisten="127.0.0.1:18197"\nphp_threads={threads}\nmax_inflight=128\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ROOT/"php.ini"))}\npersistent=true\n')
                env=dict(os.environ,SAKER_EXPERIMENTAL_ISEKAI_IO='1',SAKER_FIBER_FIXTURE_PORT=str(port))
                env.pop('PHRUNNER_EXPERIMENTAL_PERSISTENT_BOOTSTRAP',None)
                with (OUT/f'{threads}.log').open('w') as log:
                    proc=subprocess.Popen([str(ROOT/'target/release/phrunner'),'--config',str(cfg)],env=env,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
                    def req(i,mode):
                        id=f'r-{i}';body=id.encode();auth='Bearer '+id
                        c=http.client.HTTPConnection('127.0.0.1',18197,timeout=10)
                        try:
                            c.request('POST',f'/?id={id}&mode={mode}',body=body,headers={'Authorization':auth})
                            r=c.getresponse();raw=r.read();assert r.status==200,(r.status,raw[:300])
                            v=json.loads(raw);assert v['id']==id and v['mode']==mode and v['auth']==auth and v['body']==hashlib.sha256(body).hexdigest()
                            return v
                        finally:c.close()
                    try:
                        for _ in range(100):
                            assert proc.poll() is None
                            try:ready=req('ready','ready');break
                            except OSError:time.sleep(.1)
                        else:raise RuntimeError('startup')
                        tickets={ready['ticket']};boots={ready['boot']}
                        for round in range(8):
                            modes=('ready','cancel','timeout','abandon')
                            with cf.ThreadPoolExecutor(max_workers=32) as pool:
                                values=list(pool.map(lambda i:req(f'{round}-{i}',modes[i%4]),range(64)))
                            for v in values:
                                assert v['ticket'] not in tickets;tickets.add(v['ticket']);boots.add(v['boot'])
                        assert len(boots)<=threads,(threads,boots)
                        print(json.dumps(dict(threads=threads,requests=512,tickets=len(tickets),boots=len(boots))),flush=True)
                    finally:
                        if proc.poll() is None:proc.send_signal(signal.SIGINT)
                        try:proc.wait(timeout=20)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait();raise
                    assert proc.returncode==0,proc.returncode
        finally:upstream.terminate();upstream.wait(timeout=5)
print('SAKER_ISEKAI_IO_OWNER_OK',flush=True)
