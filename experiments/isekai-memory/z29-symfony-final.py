#!/usr/bin/env python3
"""Grouped reference, epoch coverage and existing cost telemetry."""
import json,os,pathlib,statistics,subprocess,sys
root,app,suite,out=map(lambda x:pathlib.Path(x).resolve(),sys.argv[1:])
here=pathlib.Path(__file__).resolve().parent
out.mkdir(parents=True,exist_ok=True)
base={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
flags=dict(TENSEI_Z27_HOLDOUT=int(os.environ.get('Z27_HOLDOUT','0')),TENSEI_RESET_MODE='tracked',TENSEI_TRACKED_EPOCH=128,TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC=128,TENSEI_NEUTRAL_BOOT=1,TENSEI_MAP_COPY='full',TENSEI_OWNERS=4,TENSEI_REPEATS=1,TENSEI_SECONDS=10,TENSEI_MM_SPLIT=0,TENSEI_MM_EXACT=0,TENSEI_MM_CENSUS=0)
source=(here/'runtime-next-suite.py').read_text()
# Reuse exact pinned vendor transformations, without executing the old suite.
scope=dict(pathlib=pathlib,app=str(app),out=out)
exec(source[source.index('f1_old='):source.index('# Differential test against')],scope)
exec(source[source.index('root=pathlib.Path(app)'):source.index('try:\n    f1_write(True)\n    f2_write(True)')],scope)
f1=scope['f1_path'];original=scope['f1_original'];candidate=scope['f1_candidate']
def vendor(on):
    f1.write_bytes(candidate if on else original)
    scope['f2_write'](on)
def run(label,arm,extra):
    dest=out/label;dest.mkdir(exist_ok=True)
    build=root/arm
    env=dict(base,**{k:str(v) for k,v in dict(flags,**extra).items()})
    (dest/'flags.json').write_text(json.dumps({k:v for k,v in env.items() if k.startswith('TENSEI_')},indent=2))
    with (dest/'driver.log').open('w') as log:
        p=subprocess.run([sys.executable,'-u',str(here/'z25-mixed-client.py'),str(build/'target/release/tensei-http-probe'),str(build/'php/bin/php'),str(app),str(suite),str(dest)],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=300)
    if p.returncode:
        print((dest/'driver.log').read_text()[-16000:],flush=True);raise SystemExit(label+' failed')
    print('TENSEI_Z2_OK',label,flush=True)
    return json.loads((dest/'samples.json').read_text()) if not extra.get('TENSEI_GATE_ONLY') else None
franken_app=pathlib.Path(os.environ['Z29_FRANKEN_APP']).resolve()
def franken(label,reset,order):
    dest=out/label;dest.mkdir(exist_ok=True)
    with (dest/'driver.log').open('w') as log:
        p=subprocess.run([sys.executable,'-u',str(here/'z29-franken-symfony.py'),str(franken_app),str(suite),str(dest),str(reset),str(order)],stdout=log,stderr=subprocess.STDOUT,timeout=300)
    if p.returncode:
        print((dest/'driver.log').read_text()[-20000:],flush=True);raise SystemExit(label+' failed')
    print((dest/'driver.log').read_text()[-5000:],flush=True)
    return json.loads((dest/'samples.json').read_text())
try:
    vendor(True)
    names=['isolated-fixed','isolated-adaptive','franken-warm','franken-reset']
    for name in names[:2]:
        for k in (1,128):
            for o in (1,4):
                run(f'gate-{name}-{k}-{o}','combined',dict(TENSEI_Z25_ADAPTIVE=int(name.endswith('adaptive')),TENSEI_MAP_COPY='block256',TENSEI_GATE_ONLY=1,TENSEI_Z2_LONG_GATE=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k,TENSEI_OWNERS=o))
    raw=[]
    for block in range(6):
        order=names[block%4:]+names[:block%4]
        if block>=4:order.reverse()
        rows={}
        for name in order:
            label=f'compare-{block}-{name}'
            if name.startswith('isolated'):
                rows[name]=run(label,'combined',dict(TENSEI_Z25_ADAPTIVE=int(name.endswith('adaptive')),TENSEI_MAP_COPY='block256',TENSEI_ORDER=block%2,TENSEI_Z27_HOLDOUT=1))
            else:
                rows[name]=franken(label,int(name.endswith('reset')),block%2)
        raw.append(rows)
        (out/'raw.json').write_text(json.dumps(raw,indent=2))
    report={}
    for name in names:
        report[name]={}
        for c in (1,64):
            pairs=[(next(x for x in b[name] if x['concurrency']==c),next(x for x in b['franken-warm'] if x['concurrency']==c)) for b in raw]
            report[name][str(c)]={m:dict(absolute=statistics.median(a[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
    for name in names[2:]:
        report[name]['singleton_isolation']=[json.loads((out/f'compare-{i}-{name}'/'isolation.json').read_text())['isolated'] for i in range(6)]
    print('TENSEI_SYMFONY_FINAL_RESULT',json.dumps(report),flush=True)
    (out/'summary.json').write_text(json.dumps(report,indent=2))
finally:
    vendor(False)
