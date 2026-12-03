#!/usr/bin/env python3
"""Run the same uncached HTTP ping workload against any compatible server."""
import argparse,json,pathlib,re,statistics,subprocess,time,urllib.request
p=argparse.ArgumentParser()
p.add_argument('--url',default='http://127.0.0.1:8080/ping')
p.add_argument('--label',default='phrunner')
p.add_argument('--output',default='benchmark-results')
a=p.parse_args()
out=pathlib.Path(a.output);out.mkdir(parents=True,exist_ok=True)
lua=pathlib.Path(__file__).with_name('metrics.lua').resolve()
samples=[]
def validate():
    with urllib.request.urlopen(a.url,timeout=10) as r:
        assert r.status==200 and r.read()==b'{"ok":true}', 'Unexpected ping response'
validate()
for c in (1,10,25,50,100):
    for rnd in range(1,5):
        base=['wrk','-t'+str(min(c,4)),'-c'+str(c)]
        warm=subprocess.run(base+['-d1s',a.url],check=True,capture_output=True,text=True).stdout
        (out/f'{a.label}-c{c}-r{rnd}-warmup.txt').write_text(warm)
        if re.search(r'Socket errors:|Non-2xx or 3xx responses: [1-9]',warm):raise RuntimeError(warm)
        result=subprocess.run(base+['-d3s','--latency','-s',str(lua),a.url],check=True,capture_output=True,text=True).stdout
        (out/f'{a.label}-c{c}-r{rnd}.txt').write_text(result)
        if re.search(r'Socket errors:|Non-2xx or 3xx responses: [1-9]',result):raise RuntimeError(result)
        r=re.search(r'Requests/sec:\s*([\d.]+)',result)
        q=re.search(r'METRIC requests=(\d+) p50_us=([\d.]+) p95_us=([\d.]+) p99_us=([\d.]+)',result)
        assert r and q and int(q[1])>0,result
        samples.append(dict(c=c,round=rnd,rps=float(r[1]),requests=int(q[1]),p50_us=float(q[2]),p95_us=float(q[3]),p99_us=float(q[4])))
        (out/f'{a.label}-samples.json').write_text(json.dumps(samples,indent=2))
        validate()
        print(result,flush=True)
(out/f'{a.label}-samples.json').write_text(json.dumps(samples,indent=2))
rows=['| Concurrency | RPS median | p50 ms | p95 ms | p99 ms |','|---:|---:|---:|---:|---:|']
for c in (1,10,25,50,100):
    group=[s for s in samples if s['c']==c]
    med=lambda k:statistics.median(s[k] for s in group)
    rows.append(f'| {c} | {med("rps"):.2f} | {med("p50_us")/1000:.3f} | {med("p95_us")/1000:.3f} | {med("p99_us")/1000:.3f} |')
report='\n'.join(rows)+'\n'
(out/f'{a.label}-report.md').write_text(report)
print(report)
