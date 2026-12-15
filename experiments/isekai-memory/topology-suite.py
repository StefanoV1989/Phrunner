#!/usr/bin/env python3
"""Same SDK and neutral corpus; separate processes start independently,
never fork an initialized PHP runtime. This is not HTTP throughput."""
import json,os,pathlib,re,statistics,subprocess,sys,time
from service_metrics import snapshot,delta
binary,php,app,suite_path,out=sys.argv[1:]
binary,php,app=map(lambda x:str(pathlib.Path(x).resolve()),(binary,php,app))
out=pathlib.Path(out).resolve();out.mkdir(parents=True,exist_ok=True)
suite=json.loads(pathlib.Path(suite_path).read_text())
work=suite['workloads'][0]
assert work['path']=='/probe?bench=1'
ini=out/'php.ini'
ini.write_text('max_execution_time=0\nmax_input_time=-1\nopcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\nopcache.file_update_protection=0\nopcache.force_restart_timeout=0\nopcache.protect_memory=0\nopcache.memory_consumption=128\nopcache.jit=tracing\nopcache.jit_buffer_size=128M\nsession.auto_start=0\nvariables_order=GPCS\ndisplay_errors=0\nlog_errors=1\nrealpath_cache_size=0\n')
env={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
env.update(suite['environment']);env.update(suite['warm_env'])
env.update(PHP_INI_SCAN_DIR='',USE_ZEND_ALLOC='1',SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR='1',TENSEI_APP=app,TENSEI_BOOTSTRAP=str(pathlib.Path(__file__).with_name('symfony.php').resolve()),TENSEI_RESET_MODE='tracked',TENSEI_TRACKED_EPOCH='32',TENSEI_NEUTRAL_BOOT='1',TENSEI_SCAN_DETAIL='1')
subprocess.run([php,'-c',str(ini),'-r',"require 'vendor/autoload.php';require 'Kernel.php';$k=new FixtureKernel('preflight');$k->boot();$k->getContainer()->get('router')->getMatcher();$k->shutdown();"],cwd=app,env=env,check=True,timeout=60)
cpus=','.join(map(str,sorted(os.sched_getaffinity(0))[:4]))
assert len(cpus.split(','))==4
results=[]
def wait_for(folder,kind,owners,ps,timeout):
    end=time.monotonic()+timeout
    while not all((folder/f'{kind}-{i}').exists() for i in range(owners)):
        assert time.monotonic()<end and all(p.poll() is None for p in ps),(folder,kind,[p.poll() for p in ps])
        time.sleep(.01)
def aggregate(ps):
    a=[snapshot(p.pid) for p in ps]
    return {k:sum(x[k] for x in a) for k in ('cpu_ticks','minor','major','rss_kib','pss_kib')}|{'pids':sorted(pid for x in a for pid in x['pids'])}
def run(owners,mode,pin,rep):
    label=f'{owners}-{mode}-pin{pin}-{rep}';folder=out/label;folder.mkdir()
    ps=[];files=[]
    try:
        for first,n in ([(0,owners)] if mode=='threads' else [(i,1) for i in range(owners)]):
            log=folder/f'process-{first}.log';f=log.open('w');files.append(f)
            cmd=['taskset','-c',cpus,binary,str(ini),str(folder),str(first),str(n),work['expected'],str(pin)]
            ps.append(subprocess.Popen(cmd,cwd=app,env=env,stdout=f,stderr=subprocess.STDOUT))
        wait_for(folder,'ready',owners,ps,120)
        before=aggregate(ps)
        duration=5
        start=time.monotonic_ns()+300_000_000;end=start+duration*1_000_000_000
        tmp=folder/'start.tmp';tmp.write_text(f'{start} {end}\n');tmp.rename(folder/'start-0')
        wait_for(folder,'done',owners,ps,30)
        after=aggregate(ps)
        (folder/'release-0').touch()
        for p in ps:assert p.wait(timeout=45)==0,(label,p.returncode)
        for f in files:f.close()
        lines=[x for log in folder.glob('process-*.log') for x in log.read_text().splitlines()]
        direct=[dict(re.findall(r'(\w+)=(-?\d+)',x)) for x in lines if x.startswith('TENSEI_DIRECT ')]
        assert len(direct)==owners and {int(x['owner']) for x in direct}==set(range(owners)),direct
        assert len({x['pid'] for x in direct})==(1 if mode=='threads' else owners)
        assert sum(x.startswith('TENSEI_HTTP_OWNER_DRAINED ') for x in lines)==owners
        jobs=sum(int(x['jobs']) for x in direct)
        native=[dict(re.findall(r'(\w+)=(\d+)',x)) for x in lines if x.startswith('TENSEI_NATIVE_WINDOW ') and ' window=1 ' in x]
        assert len(native)==owners and sum(int(x['requests']) for x in native)==jobs
        scan=[dict(re.findall(r'(\w+)=(\d+)',x)) for x in lines if x.startswith('TENSEI_SCAN_COST ')]
        assert len(scan)==owners
        row=dict(label=label,owners=owners,mode=mode,pin=pin,rep=rep,jobs=jobs,direct_ops_s=jobs/duration,
                 dispatch_us=sum(int(x['dispatch_ns']) for x in native)/jobs/1000,
                 reset_us=sum(int(x['reset_ns']) for x in native)/jobs/1000,
                 thread_cpu_us=sum(int(x['cpu_ns']) for x in direct)/jobs/1000,
                 ioctl_wall_us=sum(int(x['ioctl_ns']) for x in scan)/sum(int(x['ioctls']) for x in scan)/1000,
                 **delta(before,after,jobs))
        results.append(row);(out/'topology.json').write_text(json.dumps(results,indent=2))
        print('TENSEI_TOPOLOGY',json.dumps(row),flush=True)
    finally:
        for p in ps:
            if p.poll() is None:p.kill();p.wait()
        for f in files:f.close()
for owners in (1,2,4):
    for pin in (0,1):
        for rep in range(3):
            for mode in (('threads','processes') if rep%2==0 else ('processes','threads')):
                run(owners,mode,pin,rep)
print('TENSEI_TOPOLOGY_SUMMARY',json.dumps({
    f'{o}-pin{p}':{m:statistics.median(x['direct_ops_s'] for x in results if x['owners']==o and x['pin']==p and x['mode']==m) for m in ('threads','processes')}
    for o in (1,2,4) for p in (0,1)}),flush=True)
