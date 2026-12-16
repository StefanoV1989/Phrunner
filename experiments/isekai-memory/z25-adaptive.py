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
try:
    vendor(True)
    names=['fixed','adaptive']
    def variant(name):
        return dict(TENSEI_Z25_ADAPTIVE=int(name=='adaptive'),TENSEI_MAP_COPY='block256')
    if os.environ.get('Z27_TRAIN_ONLY')=='1':
        for name in names:
            for o in (1,4):
                run(f'train-{name}-{o}','rusttrain',dict(variant(name),TENSEI_GATE_ONLY=1,TENSEI_Z2_LONG_GATE=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=128,TENSEI_OWNERS=o))
        sys.exit(0)
    for name in names:
        for k in (1,128):
            for o in (1,4):
                run(f'gate-{name}-{k}-{o}','combined',dict(variant(name),TENSEI_GATE_ONLY=1,TENSEI_Z2_LONG_GATE=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k,TENSEI_OWNERS=o))
    raw=[]
    for rep in range(6):
        block={}
        for name in names[::1 if rep%2==0 else -1]:
            block[name]=run(f'mixed-{rep}-{name}','combined',dict(variant(name),TENSEI_ORDER=rep%2,TENSEI_Z27_HOLDOUT=1))
        raw.append(block)
        (out/'mixed-raw.json').write_text(json.dumps(raw,indent=2))
    report={}
    for name in names:
        report[name]={}
        for c in (1,64):
            pairs=[(next(x for x in b[name] if x['concurrency']==c),next(x for x in b['fixed'] if x['concurrency']==c)) for b in raw]
            report[name][str(c)]={m:dict(absolute=statistics.median(a[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
    import re
    counts={}
    for folder in sorted(out.glob('mixed-*')):
        if folder.is_dir():
            lines=(folder/'tensei.log').read_text()
            matches=re.findall(r'TENSEI_Z25_ADAPTIVE enabled=(\d+) early_rearms=(\d+)',lines)
            assert len(matches)==4, (folder,matches)
            assert all(int(e)==int(folder.name.endswith('-adaptive')) for e,_ in matches)
            counts[folder.name]=sum(int(n) for _,n in matches)
    assert len(counts)==12,counts
    assert all(v==0 for k,v in counts.items() if k.endswith('-fixed'))
    print('TENSEI_Z25_EARLY_REARMS',json.dumps(counts),flush=True)
    print('TENSEI_Z25_RESULT',json.dumps(report),flush=True)
    (out/'mixed-summary.json').write_text(json.dumps(dict(metrics=report,early_rearms=counts),indent=2))
finally:
    vendor(False)
