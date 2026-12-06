#!/usr/bin/env python3
"""Root-owned last-good SakerFile state survives worker and master restart."""
import http.client,json,os,pathlib,shutil,signal,subprocess,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[1]
MASTER=ROOT/'target/master/release/phrunner-master'
PORT=18157
assert os.geteuid()==0
with tempfile.TemporaryDirectory(prefix='saker-policy-',dir='/var/lib') as td:
    base=pathlib.Path(td);base.chmod(0o755)
    runtime=base/'runtime';shutil.copy2(ROOT/'target/release/phrunner',runtime);runtime.chmod(0o755)
    ini=base/'php.ini';shutil.copy2(ROOT/'php.ini',ini);ini.chmod(0o644)
    config=f'listen="127.0.0.1:{PORT}"\nisolate_users=true\nrestart_workers=true\n'
    sites=[('a.test',23401),('b.test',23402)]
    def state(host,uid):return base/f'.{host}.toml.{uid}.sakerfile.last-good'
    for host,uid in sites:
        app=base/host;(app/'www').mkdir(parents=True)
        (app/'www/index.php').write_text('<?php $p='+json.dumps(str(state(host,uid)))+'; echo json_encode(["pid"=>getmypid(),"read"=>@file_get_contents($p)!==false,"write"=>@file_put_contents($p,"corrupt")!==false]);')
        (app/'www/secret.txt').write_text(host)
        (app/'SakerFile').write_text('Deny ^/secret\\.txt$\n' if host=='a.test' else '')
        for path in (app,app/'www',app/'www/index.php',app/'www/secret.txt',app/'SakerFile'):os.chown(path,uid,uid)
        app.chmod(0o700);(app/'www').chmod(0o700)
        for path in (app/'www/index.php',app/'www/secret.txt',app/'SakerFile'):path.chmod(0o600)
        worker=base/f'{host}.toml'
        worker.write_text(f'[server]\nlisten="127.0.0.1:{PORT}"\nphp_threads=2\nmax_inflight=16\nhosts=["{host}"]\n[application]\nroot={json.dumps(str(app))}\npublic="www"\n[php]\nini={json.dumps(str(ini))}\n')
        os.chown(worker,0,uid);worker.chmod(0o640)
        config+=f'[[sites]]\nhosts=["{host}"]\nruntime={json.dumps(str(runtime))}\nconfig={json.dumps(str(worker))}\nuid={uid}\ngid={uid}\npersist_sakerfile=true\n'
    cfg=base/'master.toml';cfg.write_text(config);cfg.chmod(0o600)
    a=state('a.test',23401);b=state('b.test',23402)
    def get(host,path='/'):
        c=http.client.HTTPConnection('127.0.0.1',PORT,timeout=1)
        try:
            c.request('GET',path,headers={'Host':host});r=c.getresponse();return r.status,r.read()
        finally:c.close()
    def pid(host):
        status,body=get(host);assert status==200
        d=json.loads(body);assert not d['read'] and not d['write'],d
        return d['pid']
    def wait(fn):
        end=time.monotonic()+20
        while time.monotonic()<end:
            try:
                if fn():return
            except (OSError,http.client.HTTPException):pass
            time.sleep(.05)
        raise AssertionError('timeout: '+(base/'master.log').read_text())
    def publish(content):
        app=base/'a.test';tmp=app/'rules.tmp';tmp.write_text(content);os.chown(tmp,23401,23401);tmp.chmod(0o600);tmp.replace(app/'SakerFile')
    with (base/'master.log').open('wb') as log:
        def start():
            return subprocess.Popen([str(MASTER),'--config',str(cfg)],cwd='/',stdout=log,stderr=subprocess.STDOUT)
        def stop(p):
            if p.poll() is None:p.send_signal(signal.SIGTERM)
            try:p.wait(timeout=25)
            except subprocess.TimeoutExpired:p.kill();p.wait()
            assert p.returncode==0,(base/'master.log').read_text()
        p=start()
        try:
            wait(lambda:get('a.test','/secret.txt')[0]==403)
            original=pid('a.test');other=pid('b.test')
            assert get('b.test','/secret.txt')==(200,b'b.test')
            assert a.read_text()=='Deny ^/secret\\.txt$\n' and b.read_bytes()==b''
            assert a.stat().st_uid==0 and a.stat().st_mode&0o777==0o600
            publish('Deny [')
            wait(lambda:'E_PATTERN' in (base/'a.test/SakerFile.errors.log').read_text() if (base/'a.test/SakerFile.errors.log').exists() else False)
            os.kill(original,signal.SIGKILL)
            wait(lambda:pid('a.test')!=original)
            assert get('a.test','/secret.txt')[0]==403 and pid('b.test')==other
            assert a.read_text()=='Deny ^/secret\\.txt$\n'
            stop(p);p=start()
            wait(lambda:get('a.test','/secret.txt')[0]==403)
            assert get('b.test','/secret.txt')==(200,b'b.test')
            (base/'a.test/SakerFile').unlink()
            wait(lambda:'E_REMOVED' in (base/'a.test/SakerFile.errors.log').read_text())
            assert get('a.test','/secret.txt')[0]==403
            publish('')
            wait(lambda:get('a.test','/secret.txt')==(200,b'a.test'))
            assert a.read_bytes()==b'' and b.read_bytes()==b''
            stop(p);p=start()
            wait(lambda:get('a.test','/secret.txt')==(200,b'a.test'))
            pid('a.test');pid('b.test')
        finally:stop(p)
        # A corrupted protected policy must not be replaced by the valid empty
        # source during startup. No silent fallback to permissive rules.
        a.write_text('Deny [')
        bad=subprocess.run([str(MASTER),'--config',str(cfg)],cwd='/',capture_output=True,timeout=25)
        assert bad.returncode!=0,bad.stdout
        assert a.read_text()=='Deny ['
    print('PHRUNNER_SAKERFILE_DURABLE_OK isolated root-owned state worker and master restart invalid source removal empty reset corrupt state rejection and tenant write veto',flush=True)
