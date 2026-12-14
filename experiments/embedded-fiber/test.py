#!/usr/bin/env python3
import concurrent.futures as cf, hashlib, http.client, json, os, pathlib, shutil, signal, subprocess, tempfile, time
ROOT=pathlib.Path(__file__).resolve().parents[2];HERE=pathlib.Path(__file__).resolve().parent
OUT=ROOT/'fiber-runtime-results';OUT.mkdir(exist_ok=True)
def digest(n):
    x='saker'
    for _ in range(n):x=hashlib.sha256(x.encode()).hexdigest()
    return x
digests={k:digest(n) for k,n in [('io',0),('mixed',500),('cpu',3500)]}
with tempfile.TemporaryDirectory() as td:
    base=pathlib.Path(td);app=base/'app';(app/'public').mkdir(parents=True)
    shutil.copy(HERE/'index.php',app/'public/index.php')
    shutil.copy(HERE/'FiberScope.php',app/'FiberScope.php')
    shutil.copy(ROOT/'compat/phrunner.php',app/'compat.php')
    (app/'.phrunner-generation').write_text('one')
    with (OUT/'upstream.log').open('w') as log:
        upstream=subprocess.Popen(['python3','-u',str(HERE/'server.py')],stdout=subprocess.PIPE,stderr=log,text=True)
        try:
            port=int(upstream.stdout.readline());rows=[]
            for threads in (1,4):
                for persistent in (False,True):
                    for tracing in (False,True):
                        name=f'{threads}-'+('warm' if persistent else 'classic')+('-tracing' if tracing else '-nojit')
                        ini=base/(name+'.ini')
                        ini.write_text((ROOT/'php.ini').read_text().replace('opcache.jit=disable','opcache.jit=tracing\nopcache.jit_buffer_size=128M' if tracing else 'opcache.jit=disable\nopcache.jit_buffer_size=0'))
                        config=base/(name+'.toml')
                        config.write_text(f'[server]\nlisten="127.0.0.1:18197"\nphp_threads={threads}\nmax_inflight=128\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ini))}\npersistent={str(persistent).lower()}\n')
                        env=dict(os.environ,SAKER_FIBER_FIXTURE_PORT=str(port))
                        env.pop('PHRUNNER_EXPERIMENTAL_PERSISTENT_BOOTSTRAP',None)
                        with (OUT/(name+'.log')).open('w') as serverlog:
                            proc=subprocess.Popen([str(ROOT/'target/release/phrunner'),'--config',str(config)],cwd=ROOT,env=env,stdout=serverlog,stderr=subprocess.STDOUT)
                            def request(i,work='io',width=8,n=8,retain=False):
                                token=f'r-{i}';body=('body-'+token).encode();auth='Bearer '+token;sha=hashlib.sha256(body).hexdigest()
                                conn=http.client.HTTPConnection('127.0.0.1',18197,timeout=30)
                                start=time.monotonic()
                                try:
                                    conn.request('POST',f'/?id={token}&work={work}&n={n}&width={width}'+('&retain=1' if retain else ''),body=body,headers={'Authorization':auth,'Cookie':'identity='+token,'Content-Type':'application/octet-stream'})
                                    resp=conn.getresponse();data=resp.read()
                                    if retain:
                                        assert resp.status==500,(name,resp.status)
                                        return None
                                    assert resp.status==200,(name,resp.status,data[:100])
                                    value=json.loads(data)
                                    assert value['id']==token and value['auth']==auth and value['cookie']==token and value['body_hash']==sha,(name,token)
                                    assert value['results']==[[token+'-'+str(k),digests[work],sha] for k in range(n)],(name,token)
                                    assert value['zts'] and value['sapi']=='phrunner' and resp.getheader('X-Fixture-Identity')==token
                                    assert bool(value['jit']['on'])==tracing and (not tracing or value['jit']['kind']==5),value['jit']
                                    assert 1<=value['peak']<=width and (work!='cpu' or value['peak']==1)
                                    return (time.monotonic()-start,value['boot'])
                                finally:conn.close()
                            try:
                                for _ in range(100):
                                    assert proc.poll() is None,(name,proc.returncode)
                                    try:ready=request('ready');break
                                    except OSError:time.sleep(.1)
                                else:raise RuntimeError('server not ready')
                                if persistent and threads==1:
                                    before=request('before')[1];after=request('after')[1]
                                    assert before==after,(name,'not genuinely warm')
                                    request('retained',retain=True)
                                    clean=request('clean')[1]
                                    assert clean!=after,(name,'retained Fiber did not recycle')
                                    assert request('clean2')[1]==clean,(name,'no clean reuse')
                                for work in ('cpu','io','mixed'):
                                    for width in (1,8,32):
                                        for concurrency in (1,16,64):
                                            count=64
                                            start=time.monotonic()
                                            with cf.ThreadPoolExecutor(max_workers=concurrency) as pool:
                                                got=list(pool.map(lambda i:request(f'{work}-{width}-{concurrency}-{i}',work,width,32),range(count)))
                                            wall=time.monotonic()-start;lat=sorted(x[0]*1000 for x in got)
                                            row=dict(mode=name,work=work,width=width,concurrency=concurrency,requests=count,tasks=count*32,rps=count/wall,p99_ms=lat[min(count-1,int(count*.99))],boot_count=len(set(x[1] for x in got)))
                                            rows.append(row);print(json.dumps(row),flush=True)
                                            (OUT/'summary.json').write_text(json.dumps(rows,indent=2))
                                            if persistent and threads==1:assert row['boot_count']==1,(name,'unexpected recycling',row)
                            finally:
                                if proc.poll() is None:proc.send_signal(signal.SIGINT)
                                try:proc.wait(timeout=20)
                                except subprocess.TimeoutExpired:proc.kill();proc.wait();raise
                            assert proc.returncode==0,(name,proc.returncode)
        finally:
            upstream.terminate();upstream.wait(timeout=5)
print('SAKER_EMBEDDED_FIBER_SCOPE_OK',flush=True)
