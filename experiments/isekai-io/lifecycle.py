#!/usr/bin/env python3
import concurrent.futures as cf,hashlib,http.client,json,os,pathlib,shutil,signal,subprocess,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[2];HERE=pathlib.Path(__file__).resolve().parent
OUT=ROOT/'isekai-io-results';OUT.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as d:
    base=pathlib.Path(d);app=base/'app';(app/'public').mkdir(parents=True)
    shutil.copy(HERE/'lifecycle.php',app/'public/index.php');shutil.copy(ROOT/'compat/phrunner.php',app/'compat.php')
    (app/'.phrunner-generation').write_text('one')
    with (OUT/'lifecycle-upstream.log').open('w') as upstreamlog:
        upstream=subprocess.Popen(['python3','-u',str(HERE/'server.py')],stdout=subprocess.PIPE,stderr=upstreamlog,text=True)
        try:
            port=int(upstream.stdout.readline())
            for classic in (True,False):
                for threads in (1,4):
                    label=f'{"classic" if classic else "warm"}-{threads}'
                    cfg=base/'test.toml';cfg.write_text(f'[server]\nlisten="127.0.0.1:18197"\nphp_threads={threads}\nmax_inflight=128\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ROOT/"php.ini"))}\npersistent={str(not classic).lower()}\n')
                    env=dict(os.environ,SAKER_EXPERIMENTAL_ISEKAI_IO='1',SAKER_FIBER_FIXTURE_PORT=str(port),SAKER_LIFECYCLE_CLASSIC='1' if classic else '0')
                    with (OUT/f'lifecycle-{label}.log').open('w') as log:
                        proc=subprocess.Popen([str(ROOT/'target/release/phrunner'),'--config',str(cfg)],env=env,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
                        def req(i):
                            token=f'r-{i}';auth='Bearer '+token;body=token.encode()
                            conn=http.client.HTTPConnection('127.0.0.1',18197,timeout=15)
                            try:
                                conn.request('POST',f'/?id={token}',body=body,headers={'Authorization':auth,'Cookie':'probe='+token})
                                r=conn.getresponse();raw=r.read();assert r.status==200,(label,r.status,raw[:300])
                                v=json.loads(raw)
                                assert v['id']==token and v['auth']==auth and v['body']==hashlib.sha256(body).hexdigest() and v['cookie']==token and v['static']==1 and v['negative'] and r.getheader('X-Isekai-Probe')==token,(label,v)
                                return v
                            finally:conn.close()
                        try:
                            for _ in range(100):
                                assert proc.poll() is None
                                try:ready=req('ready');break
                                except OSError:time.sleep(.1)
                            else:raise RuntimeError('startup')
                            tickets={ready['ticket']};boots={ready['boot']};start=time.monotonic()
                            with cf.ThreadPoolExecutor(max_workers=32) as pool:
                                for v in pool.map(req,range(128)):
                                    assert v['ticket'] not in tickets;tickets.add(v['ticket']);boots.add(v['boot'])
                            elapsed=time.monotonic()-start
                            # The negative control is observed, never treated as safe
                            # cross-HTTP multiplexing. Existing warm guards may recycle.
                            print(json.dumps(dict(mode=label,requests=128,scopes=128*33,seconds=elapsed,boots=len(boots),tickets=len(tickets),stock_fiber_shared=True)),flush=True)
                        finally:
                            if proc.poll() is None:proc.send_signal(signal.SIGINT)
                            try:proc.wait(timeout=20)
                            except subprocess.TimeoutExpired:proc.kill();proc.wait();raise
                        assert proc.returncode==0,proc.returncode
        finally:upstream.terminate();upstream.wait(timeout=5)
print('SAKER_ISEKAI_LIFECYCLE_GATE_OK',flush=True)
