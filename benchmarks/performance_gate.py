#!/usr/bin/env python3
"""Paired uncached native HTTP screening; no historical cross-run comparison."""
import argparse,http.client,json,pathlib,re,signal,statistics,subprocess,time
p=argparse.ArgumentParser()
p.add_argument('--baseline',type=pathlib.Path,required=True)
p.add_argument('--candidate',type=pathlib.Path,required=True)
p.add_argument('--output',type=pathlib.Path,required=True)
a=p.parse_args()
root=pathlib.Path(__file__).resolve().parents[1]
a.output.mkdir(parents=True,exist_ok=True)
binaries={'baseline':a.baseline.resolve(),'candidate':a.candidate.resolve()}
samples=[]
port=18171
url=f'http://127.0.0.1:{port}'
def validate(path):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
    try:
        c.request('GET',path);r=c.getresponse()
        assert r.status==200 and r.read()==b'{"ok":true}'
    finally:c.close()
for round_ in range(4):
    order=list(binaries) if round_%2==0 else list(reversed(binaries))
    for label in order:
        log=a.output/f'{label}-{round_}.server.log'
        with log.open('wb') as stream:
            server=subprocess.Popen([str(binaries[label]),'applications/benchmark',str(port),'32','128'],cwd=root,stdout=stream,stderr=subprocess.STDOUT)
            try:
                for _ in range(200):
                    if server.poll() is not None:raise RuntimeError(log.read_text())
                    try:validate('/ping');break
                    except (OSError,http.client.HTTPException):time.sleep(.05)
                else:raise RuntimeError('server startup timeout')
                for path,c in [('/ping',25),('/ping',100),('/route/172/999999',25)]:
                    base=['wrk','-t4',f'-c{c}','-s',str(root/'benchmarks/metrics.lua')]
                    for phase,duration in [('warmup','2s'),('measure','4s')]:
                        result=subprocess.run(base+['-d'+duration,'--latency',url+path],check=True,capture_output=True,text=True,timeout=30).stdout
                        (a.output/f'{label}-{round_}-{path.replace("/","_")}-{c}-{phase}.txt').write_text(result)
                        if re.search(r'Socket errors:|Non-2xx or 3xx responses: [1-9]',result):raise RuntimeError(result)
                    r=re.search(r'Requests/sec:\s*([\d.]+)',result)
                    q=re.search(r'METRIC requests=(\d+) p50_us=([\d.]+) p95_us=([\d.]+) p99_us=([\d.]+)',result)
                    assert r and q and int(q[1])>0,result
                    samples.append(dict(label=label,round=round_,path=path,c=c,rps=float(r[1]),p95_us=float(q[3]),p99_us=float(q[4])))
                    validate(path)
            finally:
                if server.poll() is None:server.send_signal(signal.SIGTERM)
                try:server.wait(timeout=20)
                except subprocess.TimeoutExpired:server.kill();server.wait()
                assert server.returncode==0,log.read_text()
            (a.output/'samples.json').write_text(json.dumps(samples,indent=2))
summary=[]
for path,c in sorted({(s['path'],s['c']) for s in samples}):
    groups={label:[s for s in samples if s['path']==path and s['c']==c and s['label']==label] for label in binaries}
    med=lambda label,key:statistics.median(x[key] for x in groups[label])
    rps=med('candidate','rps')/med('baseline','rps')
    p95=med('candidate','p95_us')/max(1,med('baseline','p95_us'))
    p99=med('candidate','p99_us')/max(1,med('baseline','p99_us'))
    # CI screening, not proof of zero overhead. Investigate or repeat failures.
    summary.append(dict(path=path,c=c,rps_ratio=rps,p95_ratio=p95,p99_ratio=p99,passed=rps>=.95 and p95<=1.10))
(a.output/'summary.json').write_text(json.dumps(summary,indent=2))
print(json.dumps(summary,indent=2),flush=True)
assert all(s['passed'] for s in summary),'Performance regression screen failed: investigate/repeat matched samples; do not promote'
