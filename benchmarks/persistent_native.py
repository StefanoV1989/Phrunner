#!/usr/bin/env python3
"""Matched uncached classic/legacy/native HTTP and verified JIT variants.
Run --smoke to validate real runtime state and response parity without load.
The fixed-original direct benchmark remains separate and unchanged.
"""
import argparse, hashlib, http.client, json, os, pathlib, re, signal, socket, statistics, subprocess, tempfile, time
ROOT=pathlib.Path(__file__).resolve().parents[1]
P=argparse.ArgumentParser()
P.add_argument('--smoke',action='store_true')
P.add_argument('--binary',type=pathlib.Path,default=ROOT/'target/release/phrunner')
P.add_argument('--output',type=pathlib.Path,default=ROOT/'persistent-native-results')
P.add_argument('--repeats',type=int,default=3)
P.add_argument('--seconds',type=int,default=8)
args=P.parse_args()
assert 1<=args.repeats<=10 and 2<=args.seconds<=60
args.output.mkdir(parents=True,exist_ok=True)
MODES=[('classic','disable'),('legacy','disable'),('native','disable'),('native','tracing'),('native','function')]
PHP=r'''<?php
require_once dirname(__DIR__).'/compat.php';
function fixture_boot():array {
    $routes=[];
    for($i=0;$i<128;$i++) $routes['/r'.$i]=[$i, $i+1, $i+2];
    return ['routes'=>$routes,'id'=>bin2hex(random_bytes(8))];
}
function fixture_compute(array $state,string $uri,array $get,string $auth):array {
    if(parse_url($uri,PHP_URL_PATH)==='/probe'){
        $op=function_exists('opcache_get_status')?opcache_get_status(false):false;
        return ['id'=>$state['id'],'opcache'=>is_array($op)&&($op['opcache_enabled']??false),'jit'=>is_array($op)?($op['jit']??null):null,'auth'=>$auth,'query'=>$get];
    }
    $key=(int)($get['k']??0);
    $route=$state['routes']['/r'.$key]??[];
    $out=[];
    foreach($route as $x){
        $v=$x;
        for($i=0;$i<96;$i++) $v=($v*17+$i)%65521;
        $out[]=$v;
    }
    return ['route'=>$route,'result'=>$out,'auth'=>$auth];
}
$state=phrunner_run_once('fixture_boot');
if (getenv('SAKER_BENCH_MODE')==='legacy'){
    phrunner_on_request(static function(array $r) use($state):array{
        $get=[];parse_str($r['query'],$get);
        $body=json_encode(fixture_compute($state,$r['uri'],$get,$r['server']['HTTP_AUTHORIZATION']??''),JSON_THROW_ON_ERROR);
        return ['status'=>200,'headers'=>['Content-Type: application/json'],'body'=>$body];
    });
}else{
    phrunner_on_request(static function() use($state){
        header('Content-Type: application/json');
        echo json_encode(fixture_compute($state,$_SERVER['REQUEST_URI'],$_GET,$_SERVER['HTTP_AUTHORIZATION']??''),JSON_THROW_ON_ERROR);
    },native_http:true);
}
'''
def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]
def get(port,path,headers=None):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
    try:
        c.request('GET',path,headers=headers or {})
        r=c.getresponse();b=r.read()
        assert r.status==200,(r.status,b[:200])
        assert r.getheader('Content-Type')=='application/json',r.headers
        return b
    finally:c.close()
def rss(pid):
    s=pathlib.Path(f'/proc/{pid}/status').read_text()
    return {k:int(v) for k,v in re.findall(r'^(VmRSS|VmHWM):\s+(\d+) kB$',s,re.M)}
def cpu(pid):
    stat=pathlib.Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
    return (int(stat[11])+int(stat[12]))/os.sysconf('SC_CLK_TCK')
def expected_body():
    out=[]
    for x in (7,8,9):
        for i in range(96):x=(x*17+i)%65521
        out.append(x)
    return json.dumps({'route':[7,8,9],'result':out,'auth':''},separators=(',',':')).encode()
expected=expected_body()
def wrk(port,seconds,concurrency,label):
    env=dict(os.environ,SAKER_EXPECTED_BODY=expected.decode())
    p=subprocess.run(['wrk','-t4',f'-c{concurrency}',f'-d{seconds}s','--latency','-s',str(ROOT/'benchmarks/persistent_native.lua'),f'http://127.0.0.1:{port}/work?k=7'],env=env,capture_output=True,text=True,timeout=seconds+20,check=True)
    (args.output/(label+'.wrk.txt')).write_text(p.stdout+p.stderr)
    m=re.search(r'SAKER_METRIC requests=(\d+) bad=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+) duration_us=(\d+)',p.stdout)
    assert m and int(m[1])>0 and int(m[2])==0,(label,p.stdout,p.stderr)
    assert not re.search(r'Socket errors:|Non-2xx or 3xx responses:',p.stdout),(label,p.stdout)
    n,bad,p50,p95,p99,duration=map(int,m.groups())
    assert duration>0
    return dict(requests=n,rps=n*1e6/duration,p50_us=p50,p95_us=p95,p99_us=p99)
samples=[]
with tempfile.TemporaryDirectory(prefix='saker-persistent-bench-') as td:
    root=pathlib.Path(td);app=root/'app';(app/'public').mkdir(parents=True)
    (app/'compat.php').write_bytes((ROOT/'compat/phrunner.php').read_bytes())
    (app/'public/index.php').write_text(PHP)
    (app/'.phrunner-generation').write_text('benchmark')
    for repeat in range(1 if args.smoke else args.repeats):
        # Rotate mode order to reduce thermal/time-order bias.
        for mode,jit in MODES[repeat%len(MODES):]+MODES[:repeat%len(MODES)]:
            label=f'{mode}-{jit}-{repeat}'
            portnum=port();ini=root/(label+'.ini');config=root/(label+'.toml')
            ini.write_text((ROOT/'php.ini').read_text()+f'\n[opcache]\nopcache.jit={jit}\nopcache.jit_buffer_size={0 if jit=="disable" else 128}M\n')
            config.write_text(f'[server]\nlisten="127.0.0.1:{portnum}"\nphp_threads={1 if args.smoke else 4}\nmax_inflight=128\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ini))}\npersistent={str(mode!="classic").lower()}\n')
            env=dict(os.environ,SAKER_BENCH_MODE=mode)
            env.pop('PHRUNNER_EXPERIMENTAL_PERSISTENT_BOOTSTRAP',None)
            started=time.monotonic()
            with (args.output/(label+'.server.log')).open('wb') as log:
                p=subprocess.Popen([str(args.binary.resolve()),'--config',str(config)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
                try:
                    for _ in range(200):
                        assert p.poll() is None,(label,p.returncode)
                        try:first=json.loads(get(portnum,'/probe'));break
                        except OSError:time.sleep(.05)
                    else:raise AssertionError(f'{label} readiness')
                    cold_ms=(time.monotonic()-started)*1000
                    assert first['opcache'],(label,'actual OPcache unavailable',first)
                    j=first['jit'] or {}
                    if jit!='disable':
                        assert j.get('enabled') and j.get('on'),(label,'actual JIT not active',j)
                        # Zend's mode constants: tracing=5, function=0.
                        assert j.get('kind')==({'tracing':5,'function':0}[jit]),(label,j)
                    else:assert not j.get('on'),(label,j)
                    secret=json.loads(get(portnum,'/probe?private=one',{'Authorization':'Bearer one'}))
                    assert secret['auth']=='Bearer one' and secret['query']=={'private':'one'},(label,secret)
                    clean=json.loads(get(portnum,'/probe'))
                    assert clean['auth']=='' and clean['query']==[],(label,clean)
                    if args.smoke:
                        assert (first['id']==clean['id'])==(mode!='classic'),(label,first,clean)
                    assert get(portnum,'/work?k=7')==expected,label
                    print('SAKER_PERSISTENT_JIT_MODE_OK',label,json.dumps(j),flush=True)
                    if not args.smoke:
                        # Sample the actual bootstrap marker before and after
                        # each workload. Four PHP threads imply at most four
                        # initial generations, plus intentional 10k-request rotations.
                        ids={first['id'],secret['id'],clean['id']}
                        def check_generations():
                            for _ in range(16):
                                probe=json.loads(get(portnum,'/probe'))
                                assert probe['auth']=='' and probe['query']==[],(label,probe)
                                ids.add(probe['id'])
                            if mode=='classic':assert len(ids)>1,(label,'classic did not reinitialize')
                            else:
                                log_text=(args.output/(label+'.server.log')).read_text(errors='replace')
                                rotations=re.findall(r'^SAKER_PERSISTENT_ROTATE reason=request-limit requests=10000
                        check_generations()
                        for concurrency in (16,64):
                            wrk(portnum,3,concurrency,label+f'-c{concurrency}-warmup')
                            before=cpu(p.pid);t=time.monotonic()
                            row=wrk(portnum,args.seconds,concurrency,label+f'-c{concurrency}')
                            elapsed=time.monotonic()-t
                            row.update(mode=mode,jit=jit,repeat=repeat,concurrency=concurrency,cold_first_response_ms=cold_ms,
                                cpu_cores=(cpu(p.pid)-before)/elapsed,rss_kb=rss(p.pid),jit_status=j)
                            assert get(portnum,'/work?k=7')==expected,label
                            check_generations()
                            row['sampled_bootstrap_generations']=len(ids)
                            row['scheduled_rotations_total']=check_generations()
                            samples.append(row)
                            (args.output/'samples.json').write_text(json.dumps(samples,indent=2))
                            print('SAKER_PERSISTENT_SAMPLE',json.dumps(row),flush=True)
                finally:
                    if p.poll() is None:p.send_signal(signal.SIGINT)
                    try:p.wait(timeout=25)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
                assert p.returncode==0,(label,p.returncode)
            if not args.smoke and mode=='native':
                assert 'SAKER_NATIVE_RECYCLE' not in (args.output/(label+'.server.log')).read_text(errors='replace'),(label,'native recycle during workload')
if not args.smoke:
    summary=[]
    for mode,jit in MODES:
        for concurrency in (16,64):
            rows=[x for x in samples if (x['mode'],x['jit'],x['concurrency'])==(mode,jit,concurrency)]
            assert len(rows)==args.repeats
            summary.append(dict(mode=mode,jit=jit,concurrency=concurrency,**{k:statistics.median(x[k] for x in rows) for k in ('rps','p50_us','p95_us','p99_us','cpu_cores','cold_first_response_ms')},median_rss_kb=statistics.median(x['rss_kb']['VmRSS'] for x in rows)))
    (args.output/'summary.json').write_text(json.dumps(summary,indent=2))
print('SAKER_PERSISTENT_JIT_MATRIX_OK', 'smoke' if args.smoke else 'benchmark',flush=True)
,log_text,re.M)
                                all_rotations=re.findall(r'^SAKER_PERSISTENT_ROTATE .*
                        check_generations()
                        for concurrency in (16,64):
                            wrk(portnum,3,concurrency,label+f'-c{concurrency}-warmup')
                            before=cpu(p.pid);t=time.monotonic()
                            row=wrk(portnum,args.seconds,concurrency,label+f'-c{concurrency}')
                            elapsed=time.monotonic()-t
                            row.update(mode=mode,jit=jit,repeat=repeat,concurrency=concurrency,cold_first_response_ms=cold_ms,
                                cpu_cores=(cpu(p.pid)-before)/elapsed,rss_kb=rss(p.pid),jit_status=j)
                            assert get(portnum,'/work?k=7')==expected,label
                            check_generations()
                            row['sampled_bootstrap_generations']=len(ids)
                            samples.append(row)
                            (args.output/'samples.json').write_text(json.dumps(samples,indent=2))
                            print('SAKER_PERSISTENT_SAMPLE',json.dumps(row),flush=True)
                finally:
                    if p.poll() is None:p.send_signal(signal.SIGINT)
                    try:p.wait(timeout=25)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
                assert p.returncode==0,(label,p.returncode)
            if not args.smoke and mode=='native':
                assert 'SAKER_NATIVE_RECYCLE' not in (args.output/(label+'.server.log')).read_text(errors='replace'),(label,'native recycle during workload')
if not args.smoke:
    summary=[]
    for mode,jit in MODES:
        for concurrency in (16,64):
            rows=[x for x in samples if (x['mode'],x['jit'],x['concurrency'])==(mode,jit,concurrency)]
            assert len(rows)==args.repeats
            summary.append(dict(mode=mode,jit=jit,concurrency=concurrency,**{k:statistics.median(x[k] for x in rows) for k in ('rps','p50_us','p95_us','p99_us','cpu_cores','cold_first_response_ms')},median_rss_kb=statistics.median(x['rss_kb']['VmRSS'] for x in rows)))
    (args.output/'summary.json').write_text(json.dumps(summary,indent=2))
print('SAKER_PERSISTENT_JIT_MATRIX_OK', 'smoke' if args.smoke else 'benchmark',flush=True)
,log_text,re.M)
                                assert len(rotations)==len(all_rotations),(label,'unexpected rotation reason',all_rotations)
                                assert 'SAKER_NATIVE_RECYCLE' not in log_text and 'SAKER_NATIVE_REQUEST_REJECTED' not in log_text,(label,'unsafe native recycle')
                                assert len(ids)<=4+len(rotations),(label,'unexplained bootstrap generations',len(ids),len(rotations))
                                return len(rotations)
                            return 0
                        check_generations()
                        for concurrency in (16,64):
                            wrk(portnum,3,concurrency,label+f'-c{concurrency}-warmup')
                            before=cpu(p.pid);t=time.monotonic()
                            row=wrk(portnum,args.seconds,concurrency,label+f'-c{concurrency}')
                            elapsed=time.monotonic()-t
                            row.update(mode=mode,jit=jit,repeat=repeat,concurrency=concurrency,cold_first_response_ms=cold_ms,
                                cpu_cores=(cpu(p.pid)-before)/elapsed,rss_kb=rss(p.pid),jit_status=j)
                            assert get(portnum,'/work?k=7')==expected,label
                            check_generations()
                            row['sampled_bootstrap_generations']=len(ids)
                            samples.append(row)
                            (args.output/'samples.json').write_text(json.dumps(samples,indent=2))
                            print('SAKER_PERSISTENT_SAMPLE',json.dumps(row),flush=True)
                finally:
                    if p.poll() is None:p.send_signal(signal.SIGINT)
                    try:p.wait(timeout=25)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
                assert p.returncode==0,(label,p.returncode)
            if not args.smoke and mode=='native':
                assert 'SAKER_NATIVE_RECYCLE' not in (args.output/(label+'.server.log')).read_text(errors='replace'),(label,'native recycle during workload')
if not args.smoke:
    summary=[]
    for mode,jit in MODES:
        for concurrency in (16,64):
            rows=[x for x in samples if (x['mode'],x['jit'],x['concurrency'])==(mode,jit,concurrency)]
            assert len(rows)==args.repeats
            summary.append(dict(mode=mode,jit=jit,concurrency=concurrency,**{k:statistics.median(x[k] for x in rows) for k in ('rps','p50_us','p95_us','p99_us','cpu_cores','cold_first_response_ms')},median_rss_kb=statistics.median(x['rss_kb']['VmRSS'] for x in rows)))
    (args.output/'summary.json').write_text(json.dumps(summary,indent=2))
print('SAKER_PERSISTENT_JIT_MATRIX_OK', 'smoke' if args.smoke else 'benchmark',flush=True)
