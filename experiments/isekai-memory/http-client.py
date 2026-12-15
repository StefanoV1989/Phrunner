#!/usr/bin/env python3
"""Real Symfony identity gate followed by exact wrk response checks."""
import concurrent.futures,http.client,json,os,pathlib,re,signal,socket,subprocess,sys,tempfile,time
binary,php,app,suite_path,output=sys.argv[1:]
binary,php,app=map(lambda x:str(pathlib.Path(x).resolve()),(binary,php,app))
suite=json.loads(pathlib.Path(suite_path).read_text());out=pathlib.Path(output).resolve();out.mkdir(parents=True,exist_ok=True)
assert os.environ.get('GITHUB_ACTIONS')=='true'
diagnostic=os.environ.get('TENSEI_DIAGNOSTIC_NO_ACCEL')=='1'
gate_only=diagnostic or os.environ.get('TENSEI_GATE_ONLY')=='1'
mode=os.environ.get('TENSEI_RESET_MODE','cow');assert mode in ('cow','resident','warm-diagnostic','tracked','tracked-verified','resident-block','resident-bulk','disposable')
disposable=mode=='disposable'
warm_diagnostic=mode=='warm-diagnostic'
assert not(warm_diagnostic and gate_only)
cpus=','.join(map(str,sorted(os.sched_getaffinity(0))[:4]));assert len(cpus.split(','))==4
with tempfile.TemporaryDirectory(prefix='tensei-http-') as td:
    ini=pathlib.Path(td)/'php.ini'
    ini.write_text('max_execution_time=0\nmax_input_time=-1\nopcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\nopcache.file_update_protection=0\nopcache.force_restart_timeout=0\nopcache.protect_memory=0\nopcache.memory_consumption=128\nopcache.jit=tracing\nopcache.jit_buffer_size=128M\nsession.auto_start=0\nvariables_order=GPCS\ndisplay_errors=0\nlog_errors=1\nrealpath_cache_size=0\n')
    if diagnostic:
        ini.write_text(ini.read_text().replace('opcache.enable=1','opcache.enable=0').replace('opcache.enable_cli=1','opcache.enable_cli=0').replace('opcache.jit=tracing','opcache.jit=off'))
    env=dict(os.environ,**suite['environment']);env.update(suite['warm_env'])
    env.update(PHP_INI_SCAN_DIR='',USE_ZEND_ALLOC='1',SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR='1',TENSEI_APP=app,TENSEI_BOOTSTRAP=str(pathlib.Path(__file__).with_name('symfony.php').resolve()))
    preflight=r"""require 'vendor/autoload.php';require 'Kernel.php';$k=new FixtureKernel('preflight');$k->boot();$k->getContainer()->get('router')->getMatcher();$k->shutdown();"""
    subprocess.run([php,'-c',str(ini),'-r',preflight],cwd=app,env=env,check=True,timeout=60)
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    log=out/'tensei.log'
    def backtrace_live():
        if p.poll() is not None:return
        try:
            raw=subprocess.run(['sudo','-n','gdb','-batch','-ex','set pagination off','-ex','thread apply all bt 40','-ex','detach','-p',str(p.pid)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=20)
            (out/'live-backtrace.txt').write_text(raw.stdout)
            print('TENSEI_LIVE_BACKTRACE',raw.stdout[-20000:],flush=True)
        except (OSError,subprocess.TimeoutExpired) as e:print('TENSEI_LIVE_BACKTRACE_FAILED',repr(e),flush=True)
    def call(case):
        c=http.client.HTTPConnection('127.0.0.1',port,timeout=30)
        try:
            c.request(case.get('method','GET'),case['path'],case.get('body'),case.get('headers',{}))
            r=c.getresponse();body=r.read()
            if r.status==504:backtrace_live()
            assert r.status==200,(case['path'],r.status,body[:400])
            row=json.loads(body)
            for k,v in case.get('expected_json',{}).items():assert k in row and row[k]==v,(case,k,v,row)
            if case['path'].startswith('/probe') and 'identity' in case.get('expected_json',{}):
                assert bool(r.getheader('Set-Cookie'))==(case['expected_json']['identity'] is not None),row
            return row,r.getheader('x-tensei-owner')
        finally:c.close()
    with log.open('w') as l:
        p=subprocess.Popen(['taskset','-c',cpus,binary,str(port),str(ini),'4'],cwd=app,env=env,stdout=l,stderr=subprocess.STDOUT)
        try:
            until=time.monotonic()+90
            while 'TENSEI_HTTP_READY' not in log.read_text():
                assert p.poll() is None and time.monotonic()<until,log.read_text()[-12000:]
                time.sleep(.05)
            # The no-reset ceiling receives only neutral input. Never call
            # this an isolation gate; it cannot guarantee request isolation.
            cases=[x for x in suite['probes'] if x['expected_json']['identity'] is None] if warm_diagnostic else suite['probes']
            rows=[call(cases[i%len(cases)]) for i in range(64)]
            with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
                rows+=list(pool.map(call,[cases[i%len(cases)] for i in range(128)]))
            for i in range(64):
                token='tensei-'+str(i) if i%2==0 and not warm_diagnostic else None
                rows.append(call(dict(path='/__sandbox/'+str(i),headers={'X-Fixture-Identity':token} if token else {},expected_json=dict(previous=None,identity=token,route=str(i),kernel_binding=True))))
            boots={}
            fresh=set();fresh_autos=set()
            for row,owner in rows:
                assert owner in {'0','1','2','3'} and isinstance(row['boot'],str) and isinstance(row['autoload'],str),(row,owner)
                key=(row['boot'],row['autoload'])
                if disposable:
                    assert key[0] not in fresh and key[1] not in fresh_autos,(owner,key)
                    fresh.add(key[0]);fresh_autos.add(key[1]);boots.setdefault(owner,key)
                else:assert boots.setdefault(owner,key)==key,(owner,boots,key)
            assert len(boots)==4 and len(set(boots.values()))==4,boots
            with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
                jit=list(pool.map(call,[dict(path='/__jit')]*64))
            assert {owner for _,owner in jit}==set(boots),jit
            if diagnostic:
                assert all(not row['opcache'] for row,_ in jit),jit
            else:
                assert all(row['opcache'] and row['jit']['on'] and row['jit']['kind']==5 for row,_ in jit),jit
            print('TENSEI_WARM_DIAGNOSTIC_NEUTRAL_ONLY' if warm_diagnostic else 'TENSEI_HTTP_ISOLATION_OK requests=256 owners=4',flush=True)
            workload=suite['workloads'][0];lua=pathlib.Path(__file__).resolve().parents[2]/'benchmark-preflight/scripts/wrk.lua'
            samples=[]
            for repeat,levels in enumerate(() if gate_only else ((1,64),(64,1))):
                for c in levels:
                    def load(sec):
                        raw=subprocess.check_output(['taskset','-c',cpus,'wrk','-t'+str(min(c,4)),'-c'+str(c),'-d'+str(sec)+'s','--timeout','10s','--latency','-s',str(lua),'http://127.0.0.1:'+str(port)+workload['path'],'--','GET',workload['expected']],text=True,timeout=40)
                        m=re.search(r'BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)',raw)
                        assert m and 'Socket errors:' not in raw and 'Non-2xx or 3xx responses:' not in raw,raw
                        n,checked,bad,elapsed,p50,p95,p99=map(int,m.groups());assert n>0 and n==checked and bad==0 and elapsed>0,raw
                        return dict(rps=n*1e6/elapsed,p95_ms=p95/1000,p99_ms=p99/1000,concurrency=c,repeat=repeat,mode=mode)
                    load(2);sample=load(5);samples.append(sample)
                    print('TENSEI_HTTP_SAMPLE',json.dumps(sample),flush=True)
            for i in range(32):
                row,owner=call(dict(path='/__sandbox/post-load',expected_json=dict(previous=None,identity=None,route='post-load',kernel_binding=True)))
                if disposable:
                    assert row['boot'] not in fresh and row['autoload'] not in fresh_autos
                    fresh.add(row['boot']);fresh_autos.add(row['autoload'])
                else:assert (row['boot'],row['autoload'])==boots[owner]
            (out/'samples.json').write_text(json.dumps(samples,indent=2))
        finally:
            try:
                if p.poll() is None:p.send_signal(signal.SIGTERM)
                try:p.wait(timeout=40)
                except subprocess.TimeoutExpired:p.kill();p.wait();raise
            finally:print(log.read_text()[-16000:],flush=True)
            assert p.returncode==0,p.returncode
    text=log.read_text()
    assert text.count('TENSEI_HTTP_OWNER_DRAINED')==4 and 'TENSEI_HTTP_DRAINED owners=4' in text,text[-12000:]
    if gate_only and mode in ('resident-block','resident-bulk'):
        assert text.count('TENSEI_LIGHT_HTTP_OK')==4,text[-12000:]
    if disposable:
        assert text.count('TENSEI_DISPOSABLE_PROFILE')==4,text[-12000:]
    if mode.startswith('tracked'):
        assert text.count('TENSEI_TRACKED_READY')==4 and text.count('TENSEI_TRACKED_PROFILE')==4,text[-12000:]
    print('TENSEI_WARM_DIAGNOSTIC_OK' if warm_diagnostic else 'TENSEI_HTTP_DIAGNOSTIC_OK' if diagnostic else 'TENSEI_HTTP_GATE_ONLY_OK' if gate_only else 'TENSEI_HTTP_BENCH_OK',flush=True)
