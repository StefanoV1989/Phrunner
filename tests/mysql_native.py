#!/usr/bin/env python3
"""HTTP integration: actual nonpersistent PDO, same DSN, no local proxy listener."""
import concurrent.futures,json,os,pathlib,re,signal,subprocess,time,urllib.request
ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'benchmark-results'/'mysql'/'native'
OUT.mkdir(parents=True,exist_ok=True)
def run(threads,fn):
    env=dict(os.environ,PHRUNNER_PROXY_MAX=str(threads),PHRUNNER_NATIVE_MYSQL='1')
    path=OUT/f'compat-{threads}.log'
    with path.open('wb') as log:
        proc=subprocess.Popen([str(ROOT/'target/release/phrunner'),str(ROOT/'applications/native-mysql-test'),'18084',str(threads),'128'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            for _ in range(100):
                if proc.poll() is not None:raise RuntimeError('native startup failed')
                if 'PHrunner listening' in path.read_text(errors='replace'):break
                time.sleep(.1)
            else:raise RuntimeError('native server not ready')
            def get(path):
                with urllib.request.urlopen('http://127.0.0.1:18084'+path,timeout=20) as r:
                    assert r.status==200
                    return json.load(r)
            fn(get)
        finally:
            if proc.poll() is None:proc.send_signal(signal.SIGINT)
            try:proc.wait(timeout=30)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
            print(path.read_text(errors='replace'),flush=True)
    assert proc.returncode==0
    m=re.search(r'MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true',path.read_text())
    assert m and int(m[1])==threads and int(m[2])>0 and int(m[4])==0, 'native reuse/reset proof missing'
def isolation(get):
    assert get('/bad-password')=={'ok':True}
    assert get('/persistent-refused')=={'ok':True}
    a=get('/mutate');b=get('/verify')
    assert a==b,'connection ID or session defaults changed'
def stress(get):
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as ex:
        results=list(ex.map(lambda i:get('/stress?token='+str(i)),range(800)))
    assert all(v['token']==str(i) for i,v in enumerate(results))
    assert len({v['id'] for v in results})<=4
run(1,isolation)
run(4,stress)
print('MYSQL_NATIVE_PDO_OK normal PDO, actual HTTP request isolation, auth, physical reuse, 800 concurrent requests')
