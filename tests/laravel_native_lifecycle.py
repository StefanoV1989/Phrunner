#!/usr/bin/env python3
"""Laravel 13 lifecycle acceptance probe, not a compatibility claim.
Run with a separately installed actual Laravel 13 application's vendor tree:
python3 tests/laravel_native_lifecycle.py --vendor /path/to/vendor
No framework source is modified. Classic and native share the front controller.
"""
import argparse,http.client,json,os,pathlib,signal,socket,subprocess,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser()
p.add_argument('--vendor',required=True,type=pathlib.Path)
p.add_argument('--binary',type=pathlib.Path,default=ROOT/'target/release/phrunner')
p.add_argument('--output',type=pathlib.Path,default=ROOT/'benchmark-results/laravel-native')
args=p.parse_args()
vendor=args.vendor.resolve()
assert (vendor/'autoload.php').is_file() and (vendor/'laravel/framework/src/Illuminate/Foundation/Application.php').is_file()
args.output.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(prefix='saker-laravel-native-') as td:
    base=pathlib.Path(td);app=base/'app'
    for d in ['public','bootstrap/cache','config','routes','storage/logs','storage/framework/cache/data','storage/framework/sessions','storage/framework/views']:
        (app/d).mkdir(parents=True,exist_ok=True)
    (app/'vendor').symlink_to(vendor,target_is_directory=True)
    (app/'compat.php').write_bytes((ROOT/'compat/phrunner.php').read_bytes())
    (app/'.phrunner-generation').write_text('fixture')
    (app/'bootstrap/app.php').write_text(r'''<?php
use Illuminate\Foundation\Application;
use Illuminate\Support\Facades\Route;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Cookie;
use Illuminate\Auth\GenericUser;
return Application::configure(basePath: dirname(__DIR__))
    ->withRouting(using: static function () {
        Route::get('/probe', static function () {
            $identity = request()->header('X-Fixture-Identity');
            if ($identity !== null) {
                Auth::guard()->setUser(new GenericUser(['id'=>$identity]));
                Cookie::queue('fixture', $identity);
            }
            return response()->json([
                'identity'=>Auth::id(),
                'scope'=>app('fixture.scope'),
                'cookie'=>Cookie::queued('fixture')?->getValue(),
                'header'=>request()->header('X-Fixture-Identity'),
                'boot'=>app('fixture.boot'),
            ]);
        });
    })->create();
''')
    (app/'public/index.php').write_text(r'''<?php
use Illuminate\Http\Request;
require_once dirname(__DIR__).'/compat.php';
$app=phrunner_run_once(static function(){
    require_once dirname(__DIR__).'/vendor/autoload.php';
    $app=require dirname(__DIR__).'/bootstrap/app.php';
    $app->instance('fixture.boot',bin2hex(random_bytes(8)));
    $app->scoped('fixture.scope',static fn()=>request()->header('X-Fixture-Identity'));
    return $app;
});
phrunner_on_request(static fn()=> $app->handleRequest(Request::capture()),native_http:true);
''')
    failures=[]
    for mode in ['classic','native']:
        with socket.socket() as s:
            s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        cfg=base/(mode+'.toml')
        cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads=1\nmax_inflight=16\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ROOT/"php.ini"))}\npersistent={str(mode=="native").lower()}\n')
        env=dict(os.environ,APP_ENV='testing',APP_DEBUG='false',APP_KEY='base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=',SESSION_DRIVER='array',CACHE_STORE='array',LOG_CHANNEL='stderr')
        env.pop('PHRUNNER_EXPERIMENTAL_PERSISTENT_BOOTSTRAP',None)
        with (args.output/(mode+'.log')).open('wb') as log:
            proc=subprocess.Popen([str(args.binary.resolve()),'--config',str(cfg)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
            def get(identity=None):
                conn=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
                try:
                    headers={'Accept':'application/json'}
                    if identity is not None:headers['X-Fixture-Identity']=identity
                    conn.request('GET','/probe',headers=headers)
                    r=conn.getresponse();body=r.read()
                    assert r.status==200,(mode,r.status,body[:300])
                    return json.loads(body)
                finally:conn.close()
            try:
                for _ in range(100):
                    assert proc.poll() is None,(mode,proc.returncode)
                    try:first=get('alpha');break
                    except OSError:time.sleep(.1)
                else:raise AssertionError('Laravel fixture not ready')
                rows=[first,get(),get('beta'),get()]
                (args.output/(mode+'.json')).write_text(json.dumps(rows,indent=2))
                for row,identity in zip(rows,['alpha',None,'beta',None]):
                    for k in ['identity','scope','cookie','header']:
                        if row[k]!=identity:failures.append((mode,k,identity,row[k]))
                if (len({r['boot'] for r in rows})==1)!=(mode=='native'):
                    failures.append((mode,'bootstrap lifetime','persistent only in native',None))
            finally:
                if proc.poll() is None:proc.send_signal(signal.SIGINT)
                try:proc.wait(timeout=20)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            assert proc.returncode==0,(mode,proc.returncode)
    assert not failures,failures
print('SAKER_LARAVEL_NATIVE_LIFECYCLE_OK authentication, scoped services, queued cookies and bootstrap reuse',flush=True)
