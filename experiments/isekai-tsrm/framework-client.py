#!/usr/bin/env python3
"""Actual Laravel/Symfony stateless HTTP adapter gate. Never benchmark a recycled world."""
import concurrent.futures,http.client,json,os,pathlib,re,signal,socket,subprocess,sys,tempfile,time
binary=str(pathlib.Path(sys.argv[1]).resolve())
php=str(pathlib.Path(sys.argv[2]).resolve())
app=pathlib.Path(sys.argv[3]).resolve()
suite=json.loads(pathlib.Path(sys.argv[4]).read_text())
framework=sys.argv[5]
output=pathlib.Path(sys.argv[6]).resolve();output.mkdir(parents=True,exist_ok=True)
assert framework in ('laravel','symfony')
tracing='--tracing' in sys.argv[7:]
profile='--profile' in sys.argv[7:]
assert not set(sys.argv[7:])-{'--tracing','--profile'} and (not profile or tracing)
with tempfile.TemporaryDirectory(prefix='isekai-real-framework-') as td:
    root=pathlib.Path(td)
    ini=root/'php.ini'
    ini.write_text('max_execution_time=0\nmax_input_time=-1\nopcache.enable=0\nopcache.enable_cli=0\nvariables_order=GPCS\nsession.use_only_cookies=1\nsession.use_trans_sid=0\nsession.auto_start=0\ndisplay_errors=0\nlog_errors=1\n')
    if tracing:
        ini.write_text(ini.read_text().replace('opcache.enable=0','opcache.enable=1').replace('opcache.enable_cli=0','opcache.enable_cli=1')+'opcache.validate_timestamps=0\nopcache.file_update_protection=0\nopcache.force_restart_timeout=0\nopcache.protect_memory=0\nopcache.memory_consumption=128\nopcache.jit=tracing\nopcache.jit_buffer_size=128M\n')
    env=dict(os.environ,**suite['environment'])
    env.update(suite['warm_env'])
    env.update(SAKER_COMPARE_CALLBACK='1',USE_ZEND_ALLOC='1',PHP_INI_SCAN_DIR='')
    # Generate immutable metadata before starting the deployment watcher.
    if framework=='laravel':
        cache=root/'manifest';cache.mkdir()
        env.update(APP_RUNNING_IN_CONSOLE='false',APP_PACKAGES_CACHE=str(cache/'packages.php'),APP_SERVICES_CACHE=str(cache/'services.php'))
        code=r"""require 'vendor/autoload.php'; $app=require 'bootstrap/app.php';
$app->instance('request',\Illuminate\Http\Request::create('/')); $app->make(\Illuminate\Contracts\Http\Kernel::class)->bootstrap();"""
        subprocess.run([php,'-c',str(ini),'-r',code],cwd=app,env=env,check=True,timeout=60)
        for f in cache.iterdir():f.chmod(0o444)
        assert (cache/'packages.php').is_file() and (cache/'services.php').is_file()
    else:
        code=r"""require 'vendor/autoload.php';require 'Kernel.php';$kernel=new FixtureKernel('preflight');$kernel->boot();$kernel->shutdown();"""
        subprocess.run([php,'-c',str(ini),'-r',code],cwd=app,env=env,check=True,timeout=60)
    for mode in (('fixed32',) if tracing else ('classic','warm','fixed32')):
        e=dict(env)
        if mode=='fixed32':
            e['SAKER_EXPERIMENTAL_FIXED32']='1'
            e['SAKER_TRACE_WARM_SHUTDOWN']='1'
            if tracing:e['SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR']='1'
            if profile:e['SAKER_ISEKAI_PHASE_PROFILE']='1'
        else:e.pop('SAKER_EXPERIMENTAL_FIXED32',None)
        with socket.socket() as s:
            s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        cfg=root/(mode+'.toml')
        cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads=1\nmax_inflight=32\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ini))}\npersistent={str(mode!="classic").lower()}\n')
        log=output/(mode+'.log')
        with log.open('w+') as out:
            p=subprocess.Popen([binary,'--config',str(cfg)],env=e,stdout=out,stderr=subprocess.STDOUT)
            def call(case):
                c=http.client.HTTPConnection('127.0.0.1',port,timeout=30)
                try:
                    c.request(case.get('method','GET'),case['path'],case.get('body'),case.get('headers',{}))
                    r=c.getresponse();body=r.read()
                    assert r.status==200,(framework,mode,r.status,body[:400],log.read_text()[-12000:])
                    row=json.loads(body)
                    for k,v in case['expected_json'].items():assert row.get(k)==v,(mode,k,v,row)
                    assert isinstance(row['boot'],str) and isinstance(row['autoload'],str),row
                    if framework=='symfony':assert bool(r.getheader('Set-Cookie'))==(case['expected_json']['identity'] is not None),row
                    return row
                finally:c.close()
            try:
                deadline=time.monotonic()+30
                while 'PHrunner listening on' not in log.read_text():
                    assert p.poll() is None,log.read_text()
                    assert time.monotonic()<deadline,log.read_text()
                    time.sleep(.05)
                # Alternate distinct users and clean requests, then revisit all
                # worlds. A 200 obtained by recycling is not persistent reuse.
                cases=suite['probes']
                rows=[call(cases[i%len(cases)]) for i in range(96)]
                boots={r['boot'] for r in rows}
                autos={r['autoload'] for r in rows}
                expected=96 if mode=='classic' else 1 if mode=='warm' else 32
                if len(boots)!=expected or len(autos)!=expected:
                    diagnostics=list(dict.fromkeys(line for line in log.read_text().splitlines() if line.startswith('SAKER_NATIVE_')))
                    print('ISEKAI_FRAMEWORK_DIAGNOSTICS',framework,mode,flush=True)
                    for line in diagnostics:print(line,flush=True)
                assert len(boots)==len(autos)==expected,(mode,len(boots),len(autos),log.read_text()[-12000:])
                if mode!='classic':
                    assert {r['boot'] for r in rows[-32:]}==boots
                if mode=='fixed32':
                    # Concurrent distinct HTTP identities; normal sync routing.
                    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
                        more=list(pool.map(call,[cases[i%len(cases)] for i in range(64)]))
                    assert {r['boot'] for r in more}<=boots
                    assert {r['autoload'] for r in more}<=autos
                if tracing:
                    def endpoint(path):
                        c=http.client.HTTPConnection('127.0.0.1',port,timeout=30)
                        try:
                            c.request('GET',path)
                            r=c.getresponse();body=r.read()
                            assert r.status==200,(path,r.status,body[:400])
                            return body
                        finally:c.close()
                    status=json.loads(endpoint('/__jit'))
                    assert status['opcache'] and status['jit']['on'] and status['jit']['kind']==5,status
                    for workload in suite['workloads']:
                        assert endpoint(workload['path']).decode()==workload['expected']
                    assert {call(cases[i%len(cases)])['boot'] for i in range(64)}<=boots
                    if profile:
                        workload=suite['workloads'][0]
                        def sample(_):
                            assert endpoint(workload['path']).decode()==workload['expected']
                        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
                            list(pool.map(sample,range(4096)))
                        assert {call(cases[i%len(cases)])['boot'] for i in range(64)}<=boots
                    print('ISEKAI_FRAMEWORK_TRACING_OK',framework,json.dumps(status),flush=True)
                assert 'SAKER_NATIVE_RECYCLE' not in log.read_text() if mode=='fixed32' else True
                print('ISEKAI_FRAMEWORK_GATE_OK',framework,mode,'boots='+str(len(boots)),flush=True)
                (output/(mode+'.json')).write_text(json.dumps({'framework':framework,'mode':mode,'boots':len(boots),'rows':rows},indent=2))
            finally:
                if p.poll() is None:p.send_signal(signal.SIGTERM)
                try:p.wait(timeout=30)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            if p.returncode!=0:
                print('ISEKAI_FRAMEWORK_SHUTDOWN_FAILED',framework,mode,p.returncode,flush=True)
                for line in log.read_text().splitlines()[-35:]:print(line,flush=True)
            assert p.returncode==0,(mode,p.returncode,log.read_text()[-12000:])

            if profile:
                phases={}
                for name,calls,ns in re.findall(r'ISEKAI_PHASE_PROFILE phase=(\w+) calls=(\d+) ns=(\d+)',log.read_text()):
                    assert name not in phases,name
                    phases[name]={'calls':int(calls),'total_ns':int(ns),'mean_us':int(ns)/int(calls)/1000}
                required={'select','bootstrap','prepare','dispatch','cleanup','runtime','globals','restore','object_check','static_check','function_check','object_apply','static_apply','function_apply','survivors','weakmap_recheck','finalize','root'}
                assert required<=set(phases) and all(phases[k]['calls']>=4096 for k in required),phases
                assert 'SAKER_NATIVE_RECYCLE' not in log.read_text()
                (output/'phase-profile.json').write_text(json.dumps(phases,indent=2))
                print('ISEKAI_FRAMEWORK_PHASE_PROFILE',framework,json.dumps(phases),flush=True)
