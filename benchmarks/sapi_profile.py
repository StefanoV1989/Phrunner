#!/usr/bin/env python3
"""Independent sampled lifecycle profile; one process per workload."""
import os,pathlib,re,signal,subprocess,sys,time,urllib.request,json
ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'benchmark-results'/'sapi-profile'
OUT.mkdir(parents=True,exist_ok=True)
PHASES=('queue','marshal','startup','execute','shutdown','bridge_total','response')
def summarize(log,label):
    rows=[]
    for line in log.read_text(errors='replace').splitlines():
        if line.startswith('PHRUNNER_SAPI_PROFILE '):
            rows.append({k:int(v) for k,v in re.findall(r'(\w+)=(\d+)',line)})
    assert len(rows)==4 and len({r['worker'] for r in rows})==4, 'missing worker profile'
    n=sum(r['samples'] for r in rows)
    assert n>0 and sum(r['failed'] for r in rows)==0, 'invalid sampled requests'
    report={'case':label,'samples':n,'requests':sum(r['requests'] for r in rows)}
    for k in PHASES:
        report[k+'_mean_us']=sum(r[k+'_ns'] for r in rows)/n/1000
        report[k+'_max_us']=max(r[k+'_max_ns'] for r in rows)/1000
    assert all(report[k+'_mean_us']>0 for k in ('startup','execute','shutdown'))
    assert report['bridge_total_mean_us']>=sum(report[k+'_mean_us'] for k in ('startup','execute','shutdown'))
    return report
def run(label,path):
    env=dict(os.environ,PHRUNNER_SAPI_PROFILE='1')
    for k in list(env):
        if k.startswith('PHRUNNER_NATIVE_') or k.startswith('PHRUNNER_PROXY_'):env.pop(k)
    out=OUT/label;out.mkdir(exist_ok=True)
    log=out/'server.log'
    with log.open('wb') as f:
        server=subprocess.Popen([str(ROOT/'target/release/phrunner'),str(ROOT/'applications/benchmark'),'18086','4','128'],cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT)
        try:
            for _ in range(100):
                if server.poll() is not None:raise RuntimeError('profile server exited')
                try:
                    with urllib.request.urlopen('http://127.0.0.1:18086'+path,timeout=2) as resp:
                        if resp.read()==b'{"ok":true}':break
                except OSError:time.sleep(.1)
            else:raise RuntimeError('profile server not ready')
            subprocess.run([sys.executable,str(ROOT/'benchmarks/run.py'),'--url','http://127.0.0.1:18086'+path,'--label',label,'--output',str(out),'--concurrency','25','--rounds','1','--pid',str(server.pid)],cwd=ROOT,env=env,check=True)
        finally:
            if server.poll() is None:server.send_signal(signal.SIGINT)
            try:server.wait(timeout=15)
            except subprocess.TimeoutExpired:server.kill();server.wait()
    assert server.returncode==0
    return summarize(log,label)
reports=[run(label,path) for label,path in [('ping','/ping'),('route172','/route/172/999999'),('route5000','/route/5000/999999'),('middleware','/middleware')]]
(OUT/'summary.json').write_text(json.dumps(reports,indent=2))
rows=['| Case | Samples | Queue µs | Marshal µs | Startup µs | Execute µs | Shutdown µs | Bridge total µs | Response µs |','|---|---:|---:|---:|---:|---:|---:|---:|---:|']
for r in reports: rows.append('| '+r['case']+' | '+str(r['samples'])+' | '+' | '.join(f"{r[k+'_mean_us']:.3f}" for k in PHASES)+' |')
report='\n'.join(rows)+'\n'
(OUT/'report.md').write_text(report)
print(report)
