#!/usr/bin/env python3
"""Run the same uncached HTTP ping workload against any compatible server."""
import argparse,json,os,pathlib,re,statistics,subprocess,time,urllib.request
p=argparse.ArgumentParser()
p.add_argument('--url',default='http://127.0.0.1:8080/ping')
p.add_argument('--label',default='phrunner')
p.add_argument('--output',default='benchmark-results')
p.add_argument('--concurrency',default='1,10,25,50,100')
p.add_argument('--rounds',type=int,default=4)
p.add_argument('--duration',type=int,default=3,choices=range(1,121),metavar='SECONDS')
p.add_argument('--pid',type=int,action='append',default=[],help='server process roots for CPU/RSS measurement')
p.add_argument('--db-port',type=int,help='optional TCP socket-state diagnostics for the disposable DB')
p.add_argument('--method',choices=('GET','POST'),default='GET')
p.add_argument('--expected-file',type=pathlib.Path,help='exact expected HTTP body (default: {"ok":true})')
p.add_argument('--connection-close',action='store_true',help='force fresh HTTP connection per request')
a=p.parse_args()
assert 1<=a.rounds<=20
expected=a.expected_file.read_bytes() if a.expected_file else b'{"ok":true}'
wrk_env=dict(os.environ,PHRUNNER_WRK_METHOD=a.method)
concurrencies=[int(c) for c in a.concurrency.split(',')]
assert concurrencies and all(c>0 for c in concurrencies) and len(set(concurrencies))==len(concurrencies)

def resources():
    """Linux aggregate server process-tree counters (RSS double-counts shared pages)."""
    if not a.pid: return {}
    stats={}
    for entry in pathlib.Path('/proc').iterdir():
        if not entry.name.isdigit(): continue
        try:
            tail=(entry/'stat').read_text().rsplit(')',1)[1].split()
            stats[int(entry.name)]=(int(tail[1]),int(tail[11])+int(tail[12]),int(tail[21]))
        except (OSError,ValueError,IndexError): continue
    selected=set(a.pid)
    while True:
        expanded=selected|{pid for pid,(parent,_,_) in stats.items() if parent in selected}
        if expanded==selected: break
        selected=expanded
    return {pid:stats[pid][1:] for pid in selected if pid in stats}

out=pathlib.Path(a.output);out.mkdir(parents=True,exist_ok=True)
lua=pathlib.Path(__file__).with_name('metrics.lua').resolve()
samples=[]
def socket_snapshot(phase,c,rnd):
    if not a.db_port: return
    from collections import Counter
    counts=Counter()
    for filename in ('/proc/net/tcp','/proc/net/tcp6'):
        try:
            for line in pathlib.Path(filename).read_text().splitlines()[1:]:
                fields=line.split()
                if int(fields[2].rsplit(':',1)[1],16)==a.db_port: counts[fields[3]]+=1
        except OSError: pass
    data={'phase':phase,'concurrency':c,'round':rnd,'states_hex':dict(counts),'ephemeral_range':pathlib.Path('/proc/sys/net/ipv4/ip_local_port_range').read_text().strip()}
    with (out/f'{a.label}-tcp.jsonl').open('a') as log:log.write(json.dumps(data)+'\n')
def validate():
    with urllib.request.urlopen(urllib.request.Request(a.url,method=a.method,data=b'' if a.method=='POST' else None),timeout=10) as r:
        assert r.status==200 and r.read()==expected, 'Unexpected response body'
def check_wrk(result,base,c,rnd,phase):
    if not re.search(r'Socket errors:|Non-2xx or 3xx responses: [1-9]',result):
        return
    # Keep the failed measurement fatal. A separate short diagnostic run
    # distinguishes admission/queue errors from PHP/DB errors without adding
    # a Lua response callback to the timed benchmark.
    diagnostic=pathlib.Path(__file__).with_name('metrics-errors.lua').resolve()
    try:
        detail=subprocess.run(base+['-d1s','-s',str(diagnostic),a.url],
            capture_output=True,text=True,env=wrk_env,timeout=20)
        report=detail.stdout+'\n'+detail.stderr
        (out/f'{a.label}-c{c}-r{rnd}-{phase}-errors.txt').write_text(report)
        print(report,flush=True)
    except (OSError,subprocess.TimeoutExpired) as exc:
        print('Failure diagnostic unavailable: '+str(exc),flush=True)
    raise RuntimeError(result)

validate()
for c in concurrencies:
    for rnd in range(1,a.rounds+1):
        base=['wrk','-t'+str(min(c,4)),'-c'+str(c)]
        if a.connection_close:base+=['-H','Connection: close']
        socket_snapshot('before_warmup',c,rnd)
        warm=subprocess.run(base+['-d1s','-s',str(lua),a.url],check=True,capture_output=True,text=True,env=wrk_env).stdout
        (out/f'{a.label}-c{c}-r{rnd}-warmup.txt').write_text(warm)
        socket_snapshot('after_warmup',c,rnd)
        check_wrk(warm,base,c,rnd,'warmup')
        before=resources(); start=time.monotonic()
        result=subprocess.run(base+[f'-d{a.duration}s','--latency','-s',str(lua),a.url],check=True,capture_output=True,text=True,env=wrk_env).stdout
        elapsed=time.monotonic()-start; after=resources()
        (out/f'{a.label}-c{c}-r{rnd}.txt').write_text(result)
        socket_snapshot('after_measurement',c,rnd)
        check_wrk(result,base,c,rnd,'measurement')
        r=re.search(r'Requests/sec:\s*([\d.]+)',result)
        q=re.search(r'METRIC requests=(\d+) p50_us=([\d.]+) p95_us=([\d.]+) p99_us=([\d.]+)',result)
        assert r and q and int(q[1])>0,result
        samples.append(dict(c=c,round=rnd,rps=float(r[1]),requests=int(q[1]),p50_us=float(q[2]),p95_us=float(q[3]),p99_us=float(q[4])))
        if a.pid:
            assert set(before)==set(after) and all(pid in after for pid in a.pid), 'Server process tree changed during sample'
            ticks=sum(after[pid][0]-before[pid][0] for pid in after)
            samples[-1]['cpu_cores']=ticks/os.sysconf('SC_CLK_TCK')/elapsed
            samples[-1]['rss_mib_end']=sum(rss for _,rss in after.values())*os.sysconf('SC_PAGE_SIZE')/1048576
        (out/f'{a.label}-samples.json').write_text(json.dumps(samples,indent=2))
        validate()
        print(result,flush=True)
(out/f'{a.label}-samples.json').write_text(json.dumps(samples,indent=2))
rows=['| Concurrency | RPS median | p50 ms | p95 ms | p99 ms |','|---:|---:|---:|---:|---:|']
for c in concurrencies:
    group=[s for s in samples if s['c']==c]
    med=lambda k:statistics.median(s[k] for s in group)
    rows.append(f'| {c} | {med("rps"):.2f} | {med("p50_us")/1000:.3f} | {med("p95_us")/1000:.3f} | {med("p99_us")/1000:.3f} |')
report='\n'.join(rows)+'\n'
(out/f'{a.label}-report.md').write_text(report)
print(report)
