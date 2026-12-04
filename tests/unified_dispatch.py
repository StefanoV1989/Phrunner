#!/usr/bin/env python3
"""Unified static/PHP dispatch; no mandatory static mode or root PHP index."""
import http.client,json,os,pathlib,shutil,signal,subprocess,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[1]
BIN=ROOT/'target/release/phrunner'
OUT=ROOT/'benchmark-results/sapi-compat'
OUT.mkdir(parents=True,exist_ok=True)

def req(port,path,method='GET',headers=()):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
    try:
        c.putrequest(method,path)
        for key,val in headers:c.putheader(key,val)
        c.endheaders()
        r=c.getresponse()
        return r.status,r.headers,r.read()
    finally:c.close()

def start(cfg,port,log,expected):
    p=subprocess.Popen([str(BIN),'--config',str(cfg)],cwd='/tmp',stdout=log,stderr=subprocess.STDOUT,
                       env={**os.environ,'HTTP_AUTHORIZATION':'ambient-test','PHP_AUTH_USER':'ambient-test','PHP_AUTH_PW':'ambient-test'})
    try:
        for _ in range(100):
            assert p.poll() is None, p.returncode
            try:
                assert req(port,'/')[2]==expected
                return p
            except OSError:time.sleep(.1)
        raise RuntimeError('not ready')
    except BaseException:
        stop(p);raise

def stop(p):
    if p.poll() is None:p.send_signal(signal.SIGINT)
    try:p.wait(timeout=10)
    except subprocess.TimeoutExpired:p.kill();p.wait()
    assert p.returncode==0,p.returncode

with tempfile.TemporaryDirectory() as td:
    d=pathlib.Path(td)
    root=d/'site';public=root/'public'
    (public/'api').mkdir(parents=True)
    (public/'index.html').write_text('static home')
    (public/'ciao.html').write_text('ciao')
    (public/'app.js').write_text('console.log(1)')
    (public/'module.wasm').write_bytes(b'\0asm\x01\0\0\0')
    (public/'folder').mkdir()
    (public/'folder'/'index.html').write_text('folder')
    (public/'private.rs').write_text('secret')
    (public/'secret.rs.css').write_text('secret')
    (root/'secret.php').write_text('<?php return 42;')
    cfg=d/'site.toml'
    base='[server]\nlisten="127.0.0.1:18090"\nphp_threads=2\n[application]\nroot="site"\npublic="public"\n'
    cfg.write_text(base)
    with (OUT/'unified-static.log').open('wb') as log:
        p=start(cfg,18090,log,b'static home')
        try:
            assert '0 PHP ZTS threads' in (OUT/'unified-static.log').read_text()
            names=[x.read_text().strip() for x in pathlib.Path(f'/proc/{p.pid}/task').glob('*/comm')]
            assert not any(n.startswith('php-') for n in names),names
            for path,body,mime in [('/ciao.html',b'ciao','text/html'),('/app.js',b'console.log(1)','text/javascript'),('/module.wasm',b'\0asm\x01\0\0\0','application/wasm'),('/folder/',b'folder','text/html')]:
                code,h,b=req(18090,path);assert code==200 and b==body and h['Content-Type'].startswith(mime),(path,code,h,b)
                code,h,b=req(18090,path,'HEAD');assert code==200 and b==b'' and h['Content-Length']==str(len(body))
            assert req(18090,'/ciao.html','POST')[0]==405
            for path in ['/missing','/missing.html','/private.rs','/secret.rs.css','/api/index.php','/secret.php']:
                assert req(18090,path)[0]==404,path
            (public/'ciao.html').write_text('changed')
            assert req(18090,'/ciao.html')[2]==b'changed'
        finally:stop(p)
    # The same application becomes mixed with an approved nested PHP entrypoint.
    shutil.copy(ROOT/'php.ini',d/'php.ini')
    (public/'api'/'index.php').write_text("""<?php header('Content-Type: application/json');
echo json_encode(['script'=>$_SERVER['SCRIPT_NAME'],'filename'=>$_SERVER['SCRIPT_FILENAME'],
'self'=>$_SERVER['PHP_SELF'],'uri'=>$_SERVER['REQUEST_URI'],'query'=>$_GET,
'auth'=>$_SERVER['HTTP_AUTHORIZATION']??null,'user'=>$_SERVER['PHP_AUTH_USER']??null,
'pw'=>$_SERVER['PHP_AUTH_PW']??null,'private'=>require dirname(__DIR__,2).'/secret.php']);
""")
    (public/'upload.php').write_text('<?php echo "must not execute";')
    mixed=base+'[php]\nentrypoints=["/api/index.php"]\nini="php.ini"\n'
    for enabled in (True,False):
        cfg.write_text(mixed+('' if enabled else 'forward_authorization=false\n'))
        with (OUT/f'unified-mixed-{enabled}.log').open('wb') as log:
            p=start(cfg,18090,log,b'static home')
            try:
                assert req(18090,'/ciao.html')[2]==b'changed'
                assert req(18090,'/upload.php')[0]==404
                assert req(18090,'/missing')[0]==404
                code,h,b=req(18090,'/api/index.php?x=1',headers=(('Authorization','Basic dXNlcjpwYXNz'),))
                assert code==200,(code,b)
                v=json.loads(b)
                assert v['script']==v['self']=='/api/index.php' and v['filename']==str(public/'api'/'index.php'),v
                assert v['uri']=='/api/index.php?x=1' and v['query']=={'x':'1'} and v['private']==42,v
                assert (v['auth'],v['user'],v['pw'])==(('Basic dXNlcjpwYXNz','user','pass') if enabled else (None,None,None)),v
                code,_,b=req(18090,'/api/index.php',headers=(('Authorization','Bearer test-token'),))
                v=json.loads(b);assert code==200 and v['auth']==('Bearer test-token' if enabled else None) and v['user'] is None and v['pw'] is None,v
                assert req(18090,'/api/index.php',headers=(('Authorization','Bearer first'),('Authorization','Bearer second')))[0]==400
                v=json.loads(req(18090,'/api/index.php')[2])
                assert v['auth'] in (None,'') and v['user'] is None and v['pw'] is None,v
                assert req(18090,'/api/')[0]==200
                # A replaced entrypoint must still be confined; no source/target disclosure.
                script=public/'api'/'index.php'
                script.rename(script.with_suffix('.saved'))
                script.symlink_to(root/'secret.php')
                assert req(18090,'/api/index.php')[0]==404
                script.unlink();script.with_suffix('.saved').rename(script)
                assert req(18090,'/api/index.php')[0]==200
            finally:stop(p)
    print('PHRUNNER_UNIFIED_DISPATCH_OK static no Zend workers nested PHP authorization opt-out duplicate rejection private includes',flush=True)
