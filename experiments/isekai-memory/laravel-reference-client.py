#!/usr/bin/env python3
"""Official Octane worker and Cairo Laravel runtime; exact neutral corpus."""
import concurrent.futures,http.client,json,os,pathlib,re,subprocess as sp,sys,time,uuid
app,suite_path,out=map(lambda p:pathlib.Path(p).resolve(),sys.argv[1:4])
engine=sys.argv[4];order=int(sys.argv[5])
assert engine in ('franken','cairo')
from service_metrics import snapshot as proc_snapshot,delta as proc_delta
process=None; logfile=None
out.mkdir(parents=True,exist_ok=True)
suite=json.loads(suite_path.read_text())
here=pathlib.Path(__file__).resolve().parent
allowed=sorted(os.sched_getaffinity(0));assert len(allowed)>=4
cpus=','.join(map(str,allowed[:4]))
client=','.join(map(str,allowed[4:8] if len(allowed)>=8 else allowed[:4]))
name='tensekai-franken-'+uuid.uuid4().hex[:8]
port=18080
def cmd(*args):
    return sp.check_output(args,text=True,timeout=60)
def call(case):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=30)
    try:
        c.request(case.get('method','GET'),case['path'],case.get('body'),case.get('headers',{}))
        r=c.getresponse();body=r.read()
        assert r.status==case.get('status',200),(case,r.status,body[:500])
        if r.status!=200:return None
        row=json.loads(body)
        for k,v in case.get('expected_json',{}).items():assert k in row and row[k]==v,(case,k,v,row)
        return row
    finally:c.close()
def jit():
    row=call(dict(path='/__jit'))
    assert row['opcache'] and row['jit']['on'] and row['jit']['kind']==5,row
    return row
def cpu():
    if engine=='cairo':return proc_snapshot(process.pid)
    raw=cmd('curl','-fsS','--max-time','10','--unix-socket','/var/run/docker.sock','http://localhost/containers/'+name+'/stats?stream=false&one-shot=true')
    return json.loads(raw)['cpu_stats']['cpu_usage']['total_usage']
def start(workers):
    global process,logfile
    cfg=out/'Caddyfile'
    cfg.write_text('{\n auto_https off\n admin off\n frankenphp {\n num_threads 1\n max_threads '+str(workers+1)+'\n worker /app/public/index.php '+str(workers)+'\n }\n}\nhttp://127.0.0.1:'+str(port)+' {\n root * /app/public\n php_server\n}\n')
    ini=out/'jit.ini'
    ini.write_text('opcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\nopcache.file_update_protection=0\nopcache.memory_consumption=128\nopcache.jit=tracing\nopcache.jit_buffer_size=128M\nmax_execution_time=0\nmax_input_time=-1\nrealpath_cache_size=0\nvariables_order=GPCS\nmemory_limit=128M\n')
    env=dict(suite['environment'])
    if engine=='cairo':
        env.update(SAKER_COMPARE_CAIRO='1',CAIRO_HOST='127.0.0.1',CAIRO_PORT=str(port),CAIRO_THREADS=str(workers),CAIRO_IN_FLIGHT='8',CAIRO_POOL='off',CAIRO_WARM='/probe?bench=1',CAIRO_PHP_INI=str(ini))
        logfile=(out/f'cairo-{workers}.log').open('w')
        process=sp.Popen(['taskset','-c',cpus,os.environ['CAIRO_BINARY'],'serve',str(app/'server.php'),'--threads',str(workers),'--php-ini',str(ini)],cwd=app,env=dict(os.environ,**env),stdout=logfile,stderr=sp.STDOUT)
    else:
        env.update(SAKER_COMPARE_OCTANE='1',SAKER_FIXTURE_LOCAL_APP='0',APP_BASE_PATH='/app',MAX_REQUESTS='10000000',OCTANE_SERVER='frankenphp')
        args=['docker','run','-d','--name',name,'--network','host','--cpuset-cpus='+cpus,'-v',str(app)+':/app','-v',str(cfg)+':/etc/caddy/Caddyfile:ro','-v',str(ini)+':/usr/local/etc/php/conf.d/zzzz-tensekai.ini:ro']
        for k,v in env.items():args+=['-e',k+'='+str(v)]
        cmd(*args,'saker-competitive-franken')
    end=time.monotonic()+90
    while time.monotonic()<end:
        if engine=='cairo':assert process.poll() is None
        else:assert cmd('docker','inspect','-f','{{.State.Running}}',name).strip()=='true'
        try:jit();return
        except OSError:time.sleep(.25)
    raise RuntimeError('FrankenPHP not ready')
def stop(label):
    global process,logfile
    if engine=='cairo':
        if process is not None:
            process.terminate()
            try:process.wait(timeout=40)
            except sp.TimeoutExpired:process.kill();process.wait();raise
            finally:
                logfile.close()
            assert process.returncode==0,process.returncode
            process=None
        return
    sp.run(['docker','stop','-t','15',name],capture_output=True,timeout=30)
    log=sp.run(['docker','logs',name],capture_output=True,text=True,timeout=30)
    (out/(label+'.log')).write_text(log.stdout+log.stderr)
    sp.run(['docker','rm','-f',name],capture_output=True,timeout=30)
def sandbox_probe():
    dirty=call(dict(path='/__sandbox/canary',headers={'X-Fixture-Identity':'probe'}))
    clean=call(dict(path='/__sandbox/canary'))
    return dict(dirty=dirty,clean=clean,isolated=dirty.get('previous_config') is None and dirty.get('previous_binding') is None and clean.get('previous_config') is None and clean.get('previous_binding') is None and clean.get('identity') is None)
# Explicit single-worker isolation comparison, not conflated with speed.
try:
    start(1)
    for i in range(64):call(suite['probes'][i%len(suite['probes'])])
    isolation=sandbox_probe()
    (out/'isolation.json').write_text(json.dumps(isolation,indent=2))
    print('LARAVEL_REFERENCE_ISOLATION',engine,json.dumps(isolation),flush=True)
finally:stop('gate')
try:
    start(4)
    cases=suite['probes']
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(call,[cases[i%len(cases)] for i in range(128)]))
    before_jit=jit()
    rows=[]
    for c in ((1,64) if order==0 else (64,1)):
        def load(sec,timed):
            before=cpu() if timed else None
            raw=cmd('taskset','-c',client,'wrk','-t'+str(min(c,4)),'-c'+str(c),'-d'+str(sec)+'s','--timeout','10s','--latency','-s',str(here/'z25-mixed.lua'),'http://127.0.0.1:'+str(port)+'/probe?bench=1','--','GET',suite['workloads'][0]['expected'])
            if timed:
                after=cpu()
                (out/f'wrk-{c}.txt').write_text(raw)
            m=re.search(r'BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)',raw)
            assert m and 'Socket errors:' not in raw and 'Non-2xx or 3xx responses:' not in raw,raw
            n,checked,bad,elapsed,p50,p95,p99=map(int,m.groups())
            assert n>0 and checked==n and bad==0 and elapsed>0,raw
            if timed:
                cost=proc_delta(before,after,n)['cpu_us_per_response'] if engine=='cairo' else (after-before)/n/1000
                assert cost>0
                return dict(concurrency=c,rps=n*1e6/elapsed,p50_ms=p50/1000,p95_ms=p95/1000,p99_ms=p99/1000,cpu_us_per_response=cost,requests=n,duration_us=elapsed)
        load(3,False);rows.append(load(10,True))
    after_jit=jit()
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(call,[cases[i%len(cases)] for i in range(128)]))
    (out/'samples.json').write_text(json.dumps(rows,indent=2))
    (out/'jit.json').write_text(json.dumps([before_jit,after_jit],indent=2))
finally:stop('timing')
