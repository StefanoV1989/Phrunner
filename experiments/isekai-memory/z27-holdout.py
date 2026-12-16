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
        p=subprocess.run([sys.executable,'-u',str(here/'z27-holdout-client.py'),str(build/'target/release/tensei-http-probe'),str(build/'php/bin/php'),str(app),str(suite),str(dest)],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=300)
    if p.returncode:
        print((dest/'driver.log').read_text()[-16000:],flush=True);raise SystemExit(label+' failed')
    print('TENSEI_Z2_OK',label,flush=True)
    return json.loads((dest/'samples.json').read_text()) if not extra.get('TENSEI_GATE_ONLY') else None
try:
    vendor(True)
    if os.environ.get('Z27_TRAIN_ONLY')=='1':
        train_arm=os.environ.get('Z27_TRAIN_ARM','rusttrain')
        # GCC instrumentation training is deliberately single-owner, in fresh processes.
        # The optimized candidate still runs every multi-owner correctness gate below.
        owners=(1,1,1,1) if train_arm=='phptrain' else (1,4)
        for index,o in enumerate(owners):
            run(f'pgo-train-{index}-{o}',train_arm,dict(TENSEI_GATE_ONLY=1,TENSEI_Z2_LONG_GATE=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=128,TENSEI_OWNERS=o,TENSEI_MAP_COPY='block256'))
        sys.exit(0)
    names=['rustlto','combined']
    reference=names[0]
    for arm in names:
        for k in (1,128):
            for o in (1,4):
                run(f'gate-{arm}-{k}-{o}',arm,dict(TENSEI_GATE_ONLY=1,TENSEI_Z2_LONG_GATE=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k,TENSEI_OWNERS=o,TENSEI_MAP_COPY='block256'))
    raw=[]
    for rep in range(6):
        order=names[rep%len(names):]+names[:rep%len(names)]
        block={}
        for arm in order:
            block[arm]=run(f'lto-{rep}-{arm}',arm,dict(TENSEI_ORDER=rep%2,TENSEI_MAP_COPY='block256'))
        raw.append(block)
        (out/'lto-raw.json').write_text(json.dumps(raw,indent=2))
    report={}
    for arm in names:
        report[arm]={}
        for c in (1,64):
            pairs=[(next(x for x in b[arm] if x['concurrency']==c),next(x for x in b[reference] if x['concurrency']==c)) for b in raw]
            report[arm][str(c)]={m:dict(absolute=statistics.median(a[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
    print('TENSEI_Z27_RESULT',json.dumps(report),flush=True)
    (out/'lto-summary.json').write_text(json.dumps(report,indent=2))
finally:
    vendor(False)
