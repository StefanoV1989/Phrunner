#!/usr/bin/env python3
"""Screen the shared optimized runtime on real Laravel without Symfony source patches."""
import json,os,pathlib,statistics,subprocess,sys
root,app,suite,out=map(lambda x:pathlib.Path(x).resolve(),sys.argv[1:])
here=pathlib.Path(__file__).resolve().parent
out.mkdir(parents=True,exist_ok=True)
base={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
flags=dict(TENSEI_RESET_MODE='tracked',TENSEI_TRACKED_EPOCH=128,TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC=128,TENSEI_NEUTRAL_BOOT=1,TENSEI_MAP_COPY='block256',TENSEI_OWNERS=4,TENSEI_REPEATS=1,TENSEI_SECONDS=10,TENSEI_MM_SPLIT=0,TENSEI_MM_EXACT=0,TENSEI_MM_CENSUS=0)
def run(label,arm,adaptive,extra):
    dest=out/label;dest.mkdir(exist_ok=True)
    build=root/arm
    env=dict(base,**{k:str(v) for k,v in dict(flags,TENSEI_Z25_ADAPTIVE=int(adaptive),**extra).items()})
    (dest/'flags.json').write_text(json.dumps({k:v for k,v in env.items() if k.startswith('TENSEI_')},indent=2))
    with (dest/'driver.log').open('w') as log:
        p=subprocess.run([sys.executable,'-u',str(here/'laravel-client.py'),str(build/'target/release/tensei-http-probe'),str(build/'php/bin/php'),str(app),str(suite),str(dest)],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=300)
    if p.returncode:
        print((dest/'driver.log').read_text()[-20000:],flush=True);raise SystemExit(label+' failed')
    print('TENSEI_LARAVEL_OK',label,flush=True)
    return json.loads((dest/'samples.json').read_text()) if not extra.get('TENSEI_GATE_ONLY') else None
def gate(k,o):
    return dict(TENSEI_GATE_ONLY=1,TENSEI_Z2_LONG_GATE=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k,TENSEI_OWNERS=o)

refs={k:pathlib.Path(os.environ[k.upper()+'_APP']).resolve() for k in ('franken','cairo')}
def reference(label,kind,order):
    dest=out/label;dest.mkdir(exist_ok=True)
    with (dest/'driver.log').open('w') as log:
        p=subprocess.run([sys.executable,'-u',str(here/'laravel-reference-client.py'),str(refs[kind]),str(suite),str(dest),kind,str(order)],stdout=log,stderr=subprocess.STDOUT,timeout=300)
    if p.returncode:
        print((dest/'driver.log').read_text()[-16000:],flush=True);raise RuntimeError(label+' failed')
    print((dest/'driver.log').read_text()[-5000:],flush=True)
    return json.loads((dest/'samples.json').read_text())
for k in (1,128):
    for o in (1,4):run(f'gate-{k}-{o}','combined',False,gate(k,o))
names=['isolated','franken','cairo'];raw=[];failures={}
for block in range(6):
    rows={}
    order=names[block%3:]+names[:block%3]
    if block>=3:order.reverse()
    for name in order:
        if name in failures:continue
        label=f'pair-{block}-{name}'
        if name=='isolated':
            rows[name]=run(label,'combined',False,dict(TENSEI_Z27_HOLDOUT=1,TENSEI_ORDER=block%2))
        else:
            try:rows[name]=reference(label,name,block%2)
            except (RuntimeError,subprocess.TimeoutExpired) as e:
                failures[name]=str(e)
    raw.append(rows)
    (out/'raw.json').write_text(json.dumps(raw,indent=2))
report={}
for name in names[1:]:
    if name in failures:continue
    report[name]={}
    for c in (1,64):
        pairs=[(next(x for x in b['isolated'] if x['concurrency']==c),next(x for x in b[name] if x['concurrency']==c)) for b in raw]
        assert len(pairs)==6
        report[name][str(c)]={m:dict(isolated=statistics.median(a[m] for a,b in pairs),reference=statistics.median(b[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
    report[name]['singleton_isolation']=[json.loads((out/f'pair-{i}-{name}'/'isolation.json').read_text())['isolated'] for i in range(6)]
print('LARAVEL_COMPETITOR_RESULT',json.dumps(dict(report=report,failures=failures)),flush=True)
(out/'summary.json').write_text(json.dumps(dict(report=report,failures=failures),indent=2))
if failures:raise SystemExit('Incomplete competitor screening; valid arms preserved')
