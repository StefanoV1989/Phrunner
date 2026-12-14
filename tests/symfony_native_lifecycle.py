#!/usr/bin/env python3
"""Actual Symfony FrameworkBundle: classic, warm kernel, request-local kernel.
Exploratory native compatibility; an isolated recycled response is not reuse.
"""
import shutil
import argparse,http.client,json,os,pathlib,signal,socket,subprocess,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser()
p.add_argument('--vendor',required=True,type=pathlib.Path)
p.add_argument('--binary',type=pathlib.Path,default=ROOT/'target/release/phrunner')
p.add_argument('--output',type=pathlib.Path,default=ROOT/'benchmark-results/symfony-native')
p.add_argument('--probe',action='store_true')
p.add_argument('--export-app',type=pathlib.Path,help='export the identical real framework fixture without starting the server')
args=p.parse_args()
vendor=args.vendor.resolve()
assert (vendor/'autoload.php').is_file()
installed=json.loads((vendor/'composer/installed.json').read_text())
packages=installed['packages'] if isinstance(installed,dict) else installed
framework=next(p for p in packages if p['name']=='symfony/framework-bundle')
version=framework['version'].lstrip('v')
assert version.startswith('8.2.'),version
args.output.mkdir(parents=True,exist_ok=True)
(args.output/'framework.json').write_text(json.dumps(framework,indent=2))
print('SAKER_SYMFONY_VERSION',version,flush=True)
with tempfile.TemporaryDirectory(prefix='saker-symfony-native-') as td:
    base=pathlib.Path(td);app=base/'app'
    for d in ['public','config','storage/logs','storage/framework/cache']:
        (app/d).mkdir(parents=True,exist_ok=True)
    (app/'vendor').symlink_to(vendor,target_is_directory=True)
    (app/'composer.json').write_text(json.dumps({'name':'saker/symfony-fixture','require':{'symfony/framework-bundle':version}}))
    (app/'compat.php').write_bytes((ROOT/'compat/phrunner.php').read_bytes())
    shutil.copytree(ROOT/'adapters/php/src',app/'saker-callback')
    (app/'.phrunner-generation').write_text('fixture')
    (app/'Kernel.php').write_text(r'''<?php
use Symfony\Bundle\FrameworkBundle\Kernel\MicroKernelTrait;
use Symfony\Component\DependencyInjection\Loader\Configurator\ContainerConfigurator;
use Symfony\Component\Routing\Loader\Configurator\RoutingConfigurator;
use Symfony\Component\HttpKernel\Kernel;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Cookie;
final class FixtureState {
    public ?string $identity=null;
    public function reset():void {$this->identity=null;}
}
final class FixtureUnresetState {
    public ?string $identity=null;
}
final class FixtureKernel extends Kernel {
    use MicroKernelTrait;
    private string $fixtureBoot;
    public function __construct(private string $fixtureAutoload) {
        parent::__construct('prod',false);
        $this->fixtureBoot=bin2hex(random_bytes(8));
    }
    public function __clone() {
        parent::__clone();
        // The official Symfony local worker runner clones the kernel after shutdown.
        $this->fixtureBoot=bin2hex(random_bytes(8));
    }
    public function getProjectDir():string {return __DIR__;}
    public function getCacheDir():string {return __DIR__.'/storage/framework/cache';}
    public function getLogDir():string {return __DIR__.'/storage/logs';}
    private function configureContainer(ContainerConfigurator $container):void {
        $container->extension('framework',['secret'=>'fixture-only','http_method_override'=>false]);
        $container->services()->set('fixture.state',FixtureState::class)->public()
            ->tag('kernel.reset',['method'=>'reset']);
        $container->services()->set('fixture.unreset',FixtureUnresetState::class)->public();
    }
    private function configureRoutes(RoutingConfigurator $routes):void {
        $routes->add('probe','/probe')->controller([$this,'probe'])->methods(['GET','POST']);
        $routes->add('jit','/__jit')->controller([$this,'jit'])->methods(['GET']);
        $routes->add('sandbox_probe','/__sandbox/{value}')->controller([$this,'sandboxProbe'])->methods(['GET']);
    }
    public function sandboxProbe(Request $request, string $value):JsonResponse {
        $container=$this->getContainer();
        $state=$container->get('fixture.unreset');
        $previous=$state->identity;
        $identity=$request->headers->get('X-Fixture-Identity');
        if ($identity!==null) $state->identity=$identity;
        return new JsonResponse(['previous'=>$previous,'identity'=>$state->identity,'route'=>$value,
            'kernel_binding'=>$container->get('kernel')===$this,
            'boot'=>$this->fixtureBoot,'autoload'=>$this->fixtureAutoload]);
    }
    public function jit():JsonResponse {
        $status=opcache_get_status(false);
        return new JsonResponse(['opcache'=>is_array($status)&&($status['opcache_enabled']??false),'jit'=>is_array($status)?($status['jit']??null):null]);
    }
    public function probe(Request $request):JsonResponse {
        $state=$this->getContainer()->get('fixture.state');
        $identity=$request->headers->get('X-Fixture-Identity');
        if($identity!==null) $state->identity=$identity;
        $data=[
            'identity'=>$state->identity,
            'header'=>$identity,
            'cookie'=>$request->cookies->get('fixture'),
            'boot'=>$request->query->get('bench')==='1'?null:$this->fixtureBoot,
            'autoload'=>$request->query->get('bench')==='1'?null:$this->fixtureAutoload,
        ];
        if($request->query->get('bench')!=='1') {
            $data['query']=$request->query->get('canary');
            $data['body']=$request->getPayload()->get('payload');
            $data['auth']=$request->headers->get('Authorization');
        }
        $response=new JsonResponse($data);
        if($identity!==null) $response->headers->setCookie(Cookie::create('fixture',$identity));
        return $response;
    }
}
''')
    (app/'public/index.php').write_text(r'''<?php
use Symfony\Component\HttpFoundation\Request;
if (getenv('SAKER_COMPARE_SYMFONY_RUNTIME') === '1') {
    // Standard Symfony Runtime entrypoint, not our diagnostic worker trampoline.
    // Composer's generated runtime autoloader re-includes this front controller.
    require_once dirname(__DIR__).'/vendor/autoload_runtime.php';
    require_once dirname(__DIR__).'/Kernel.php';
    return static fn()=>new FixtureKernel(bin2hex(random_bytes(8)));
}
require_once dirname(__DIR__).'/compat.php';
if (getenv('SAKER_COMPARE_CALLBACK') === '1') {
    require_once dirname(__DIR__).'/vendor/autoload.php';
    require_once dirname(__DIR__).'/Kernel.php';
    require_once dirname(__DIR__).'/saker-callback/Http.php';
    require_once dirname(__DIR__).'/saker-callback/Symfony.php';
    require_once dirname(__DIR__).'/saker-callback/SymfonySandbox.php';
    $id=bin2hex(random_bytes(8));
    if (\Saker\Callback\Symfony::serve(static fn()=>new FixtureKernel($id),
        warm:getenv('SAKER_SYMFONY_LOCAL')!=='1', sandbox:getenv('SAKER_COMPARE_SANDBOX')==='1')) return;
}
$warm=phrunner_run_once(static function(){
    require_once dirname(__DIR__).'/vendor/autoload.php';
    require_once dirname(__DIR__).'/Kernel.php';
    $autoload=bin2hex(random_bytes(8));
    if(getenv('SAKER_SYMFONY_LOCAL')==='1')return $autoload;
    $kernel=new FixtureKernel($autoload);
    $kernel->boot();
    return $kernel;
});
phrunner_on_request(static function() use($warm){
    $kernel=is_string($warm)?new FixtureKernel($warm):$warm;
    $request=Request::createFromGlobals();
    $response=$kernel->handle($request);
    $response->send(false);
    $kernel->terminate($request,$response);
},native_http:true);
''')
    if args.export_app:
        shutil.copytree(app,args.export_app)
        raise SystemExit(0)
    results={}
    identities=['alpha',None,'beta',None,'gamma',None]
    for mode in ('classic','warm','local'):
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        cfg=base/(mode+'.toml')
        cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads=1\nmax_inflight=16\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ROOT/"php.ini"))}\npersistent={str(mode!="classic").lower()}\n')
        env=dict(os.environ,APP_ENV='prod',APP_DEBUG='0',SAKER_SYMFONY_LOCAL='0' if mode=='warm' else '1')
        env.pop('PHRUNNER_EXPERIMENTAL_PERSISTENT_BOOTSTRAP',None)
        with (args.output/(mode+'.log')).open('wb') as log:
            proc=subprocess.Popen([str(args.binary.resolve()),'--config',str(cfg)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
            rows=[];failures=[];isolation=[]
            def get(identity):
                c=http.client.HTTPConnection('127.0.0.1',port,timeout=10)
                try:
                    headers={'Accept':'application/json'}
                    if identity is not None:headers.update({'X-Fixture-Identity':identity,'Cookie':'fixture='+identity})
                    c.request('GET','/probe',headers=headers)
                    r=c.getresponse();body=r.read()
                    assert r.status==200,(mode,r.status,body[:300])
                    row=json.loads(body)
                    row['set_cookie']=bool(r.getheader('Set-Cookie'))
                    return row
                finally:c.close()
            def check(row,identity):
                rows.append(row)
                for key in ('identity','header','cookie'):
                    if row.get(key)!=identity:isolation.append((key,identity,row.get(key)))
                if row['set_cookie']!=(identity is not None):isolation.append(('set_cookie',identity,row['set_cookie']))
            try:
                for _ in range(100):
                    assert proc.poll() is None,(mode,proc.returncode)
                    try:first=get(identities[0]);break
                    except OSError:time.sleep(.1)
                else:raise AssertionError('Symfony fixture not ready')
                check(first,identities[0])
                for identity in identities[1:]:check(get(identity),identity)
                for key,expected in [('boot',1 if mode=='warm' else len(rows)),('autoload',len(rows) if mode=='classic' else 1)]:
                    actual=len({r[key] for r in rows})
                    if actual!=expected:failures.append((key+' lifetime',expected,actual))
            except (AssertionError,RuntimeError,OSError,ValueError,KeyError,http.client.HTTPException) as exc:
                failures.append(('execution',str(exc)))
            finally:
                if proc.poll() is None:proc.send_signal(signal.SIGINT)
                try:proc.wait(timeout=20)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            if proc.returncode!=0:failures.append(('server exit',proc.returncode))
            failures.extend(isolation)
            results[mode]={'passed':not failures,'failures':failures,'isolation_failures':isolation,'rows':rows}
            print('SAKER_SYMFONY_PROBE',mode,json.dumps(results[mode]),flush=True)
    (args.output/'results.json').write_text(json.dumps(results,indent=2))
    assert results['classic']['passed'],results['classic']['failures']
    assert not any(results[m]['isolation_failures'] for m in ('warm','local')),results
    if not any(results[m]['passed'] for m in ('warm','local')):
        print('SAKER_SYMFONY_NATIVE_NOT_VALIDATED',flush=True)
        if not args.probe:raise SystemExit(1)
    else:print('SAKER_SYMFONY_PROBE_PASS',','.join(m for m in ('warm','local') if results[m]['passed']),flush=True)
