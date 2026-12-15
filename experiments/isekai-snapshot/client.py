#!/usr/bin/env python3
"""Fork/COW POC: real framework, same fixture as retained Warm. No live DB."""
import concurrent.futures,http.client,json,os,pathlib,re,signal,socket,statistics,subprocess,sys,tempfile,time
master,gateway,php,app,suite_path,framework,output=sys.argv[1:]
master,gateway,php,app=map(lambda x:str(pathlib.Path(x).resolve()),(master,gateway,php,app))
suite=json.loads(pathlib.Path(suite_path).read_text())
output=pathlib.Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
assert os.environ.get('GITHUB_ACTIONS')=='true' and framework in ('symfony','laravel')
exit_mode=os.environ.get('ISEKAI_SNAPSHOT_EXIT_MODE','full')
assert exit_mode in ('full','request','raw-diagnostic')
print('ISEKAI_SNAPSHOT_EXIT_MODE',framework,exit_mode,flush=True)
if exit_mode=='raw-diagnostic':print('ISEKAI_SNAPSHOT_TIMING_ONLY: skips PHP shutdown; not a lifecycle compatibility result',flush=True)
cpus=','.join(map(str,sorted(os.sched_getaffinity(0))[:4]))
assert len(cpus.split(','))==4
with tempfile.TemporaryDirectory(prefix='isekai-cow-') as td:
    root=pathlib.Path(td);ini=root/'php.ini';sock=root/'world.sock'
    ini.write_text('max_execution_time=0\nmax_input_time=-1\nopcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\nopcache.file_update_protection=0\nopcache.memory_consumption=128\nopcache.jit=tracing\nopcache.jit_buffer_size=128M\nsession.auto_start=0\ndisplay_errors=0\nlog_errors=1\n')
    env=dict(os.environ,**suite['environment']);env.update(suite['warm_env'])
    env.update(PHP_INI_SCAN_DIR='',USE_ZEND_ALLOC='1',ISEKAI_SNAPSHOT_APP=app,ISEKAI_SNAPSHOT_FRAMEWORK=framework,ISEKAI_SNAPSHOT_SOCKET=str(sock),ISEKAI_SNAPSHOT_WIDTH='8')
    if framework=='laravel':
        cache=root/'manifest';cache.mkdir()
        env.update(APP_RUNNING_IN_CONSOLE='false',APP_PACKAGES_CACHE=str(cache/'packages.php'),APP_SERVICES_CACHE=str(cache/'services.php'))
        code=r"""require 'vendor/autoload.php';$a=require 'bootstrap/app.php';$a->instance('request',\Illuminate\Http\Request::create('/'));$a->make(\Illuminate\Contracts\Http\Kernel::class)->bootstrap();"""
    else:
        code=r"""require 'vendor/autoload.php';require 'Kernel.php';$k=new FixtureKernel('preflight');$k->boot();$k->getContainer()->get('router')->getMatcher();$k->shutdown();"""
    subprocess.run([php,'-c',str(ini),'-r',code],cwd=app,env=env,check=True,timeout=60)
    if framework=='laravel':
        for f in cache.iterdir():f.chmod(0o444)
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    masterlog=output/'master.log';gatewaylog=output/'gateway.log'
    def ready(p,path,marker):
        until=time.monotonic()+60
        while marker not in path.read_text():
            assert p.poll() is None and time.monotonic()<until,path.read_text()[-10000:]
            time.sleep(.025)
    def stop(p):
        if p.poll() is None:p.send_signal(signal.SIGTERM)
        try:p.wait(timeout=40)
        except subprocess.TimeoutExpired:p.kill();p.wait();raise
        assert p.returncode==0,p.returncode
    def request(path,method='GET',body=None,headers=None):
        c=http.client.HTTPConnection('127.0.0.1',port,timeout=20)
        try:
            c.request(method,path,body,headers or {})
            r=c.getresponse();data=r.read()
            assert r.status==200,(path,r.status,data[:400])
            return data,dict(r.getheaders())
        finally:c.close()
    script=pathlib.Path(__file__).with_name('master.php').resolve()
    with masterlog.open('w') as mo,gatewaylog.open('w') as go:
        mp=subprocess.Popen(['taskset','-c',cpus,master,str(ini),str(script)],env=env,cwd=app,stdout=mo,stderr=subprocess.STDOUT)
        gp=None
        try:
            ready(mp,masterlog,'ISEKAI_SNAPSHOT_READY')
            gp=subprocess.Popen(['taskset','-c',cpus,gateway,str(port),str(sock)],env=env,stdout=go,stderr=subprocess.STDOUT)
            ready(gp,gatewaylog,'ISEKAI_SNAPSHOT_GATEWAY_READY')
            def verify(case):
                body,headers=request(case['path'],case.get('method','GET'),case.get('body'),case.get('headers'))
                row=json.loads(body)
                for k,v in case['expected_json'].items():assert row.get(k)==v,(k,v,row)
                h={k.lower():v for k,v in headers.items()}
                assert h['x-isekai-child']!=h['x-isekai-master']
                return row,h
            # Distinct synthetic identities, concurrent and sequential.
            cases=suite['probes']
            observations=[verify(cases[i%len(cases)]) for i in range(64)]
            with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
                observations+=list(pool.map(verify,[cases[i%len(cases)] for i in range(128)]))
            # Mutate unreset state, not just tagged reset services.
            for i in range(64):
                identity='snapshot-'+str(i) if i%2==0 else None
                expected=dict(previous=None,identity=identity,route=str(i),kernel_binding=True) if framework=='symfony' else dict(previous_config=None,previous_binding=None,config=identity,binding=identity,identity=identity,scope=identity,route=str(i),request_binding=True,application_binding=True)
                observations.append(verify(dict(path='/__sandbox/'+str(i),headers={'X-Fixture-Identity':identity} if identity else {},expected_json=expected)))
            boots={x['boot'] for x,_ in observations};autoloads={x['autoload'] for x,_ in observations}
            masters={h['x-isekai-master'] for _,h in observations};clones={h['x-isekai-clone'] for _,h in observations}
            assert len(boots)==len(autoloads)==len(masters)==1 and len(clones)==len(observations),(boots,autoloads,masters,len(clones))
            jit=json.loads(request('/__jit')[0])
            assert jit['opcache'] and jit['jit']['on'] and jit['jit']['kind']==5,jit
            print('ISEKAI_SNAPSHOT_MEMORY_PROBE_OK' if exit_mode=='raw-diagnostic' else 'ISEKAI_SNAPSHOT_ISOLATION_OK',framework,'requests='+str(len(observations)),'distinct_clones='+str(len(clones)),'master='+next(iter(masters)),flush=True)
            workload=suite['workloads'][0]
            assert request(workload['path'])[0].decode()==workload['expected']
            lua=pathlib.Path(__file__).resolve().parents[2]/'benchmark-preflight/scripts/wrk.lua'
            samples=[]
            for repeat,levels in enumerate(((1,64),(64,1))):
                for c in levels:
                    def load(sec):
                        cmd=['taskset','-c',cpus,'wrk','-t'+str(min(c,4)),'-c'+str(c),'-d'+str(sec)+'s','--timeout','10s','--latency','-s',str(lua),'http://127.0.0.1:'+str(port)+workload['path'],'--','GET',workload['expected']]
                        raw=subprocess.check_output(cmd,text=True,timeout=40)
                        m=re.search(r'BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)',raw)
                        assert m and 'Socket errors:' not in raw and 'Non-2xx or 3xx responses:' not in raw,raw
                        n,checked,bad,elapsed,p50,p95,p99=map(int,m.groups())
                        assert n>0 and n==checked and bad==0 and elapsed>0,raw
                        return dict(rps=n*1e6/elapsed,p95_ms=p95/1000,p99_ms=p99/1000,concurrency=c,repeat=repeat,exit_mode=exit_mode)
                    load(2);sample=load(5);samples.append(sample)
                    print('ISEKAI_SNAPSHOT_SAMPLE',framework,json.dumps(sample),flush=True)
            (output/'samples.json').write_text(json.dumps(samples,indent=2))
            # Recheck after throughput: no user-state leakage, no reboot.
            row,_=verify(dict(path='/__sandbox/post-load',expected_json=dict(previous=None) if framework=='symfony' else dict(previous_config=None,previous_binding=None)))
            assert row['boot'] in boots
        finally:
            try:
                if gp is not None:stop(gp)
            finally:
                try:stop(mp)
                finally:
                    for path in (masterlog,gatewaylog):
                        print('ISEKAI_SNAPSHOT_LOG_TAIL',path.name,flush=True)
                        print(path.read_text()[-12000:],flush=True)
        log=masterlog.read_text()
        m=re.search(r'ISEKAI_SNAPSHOT_DRAINED master=\d+ spawned=(\d+) reaped=(\d+) failed=(\d+)',log)
        assert m and m[1]==m[2] and m[3]=='0',log[-10000:]
        lifecycle=re.search(r'ISEKAI_SNAPSHOT_LIFECYCLE mode=(\S+) fork_calls=(\d+) fork_ns=(\d+) reaps=(\d+) child_user_us=(\d+) child_sys_us=(\d+) minor_faults=(\d+) major_faults=(\d+)',log)
        assert lifecycle and lifecycle[1]==exit_mode and lifecycle[2]==m[1] and lifecycle[4]==m[2],log[-10000:]
        count=int(lifecycle[2])
        floor=re.search(r'ISEKAI_SNAPSHOT_FORK_FLOOR count=(\d+) fork_mean_us=([\d.]+) fork_exit_wait_mean_us=([\d.]+)',log)
        assert floor,log[-10000:]
        phases=re.findall(r'ISEKAI_SNAPSHOT_PHASE seq=\d+ prepare_us=([\d.]+) dispatch_us=([\d.]+) reply_us=([\d.]+)',log)
        assert phases,log[-10000:]
        report=dict(exit_mode=exit_mode,clones=count,fork_mean_us=int(lifecycle[3])/count/1000,child_user_mean_us=int(lifecycle[5])/count,child_sys_mean_us=int(lifecycle[6])/count,minor_faults_mean=int(lifecycle[7])/count,major_faults_mean=int(lifecycle[8])/count,bare_fork_mean_us=float(floor[2]),bare_fork_exit_wait_mean_us=float(floor[3]),sampled_phases=len(phases),phase_median_us={k:statistics.median(float(x[i]) for x in phases) for i,k in enumerate(('prepare','dispatch','reply'))})
        print('ISEKAI_SNAPSHOT_LIFECYCLE_SUMMARY',framework,json.dumps(report),flush=True)
        (output/'lifecycle.json').write_text(json.dumps(report,indent=2))
        print('ISEKAI_SNAPSHOT_BENCH_OK' if exit_mode!='raw-diagnostic' else 'ISEKAI_SNAPSHOT_RAW_TIMING_OK',framework,exit_mode,m.groups(),flush=True)
