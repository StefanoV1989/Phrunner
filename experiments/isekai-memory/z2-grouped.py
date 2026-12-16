#!/usr/bin/env python3
"""Grouped reference, epoch coverage and existing cost telemetry."""
import json,os,pathlib,statistics,subprocess,sys
root,app,suite,out=map(lambda x:pathlib.Path(x).resolve(),sys.argv[1:])
here=pathlib.Path(__file__).resolve().parent
out.mkdir(parents=True,exist_ok=True)
base={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
flags=dict(TENSEI_RESET_MODE='tracked',TENSEI_TRACKED_EPOCH=128,TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC=128,TENSEI_NEUTRAL_BOOT=1,TENSEI_MAP_COPY='full',TENSEI_OWNERS=4,TENSEI_REPEATS=1,TENSEI_SECONDS=10,TENSEI_MM_SPLIT=0,TENSEI_MM_EXACT=0,TENSEI_MM_CENSUS=0)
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
        p=subprocess.run([sys.executable,'-u',str(here/'http-client.py'),str(build/'target/release/tensei-http-probe'),str(build/'php/bin/php'),str(app),str(suite),str(dest)],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=300)
    if p.returncode:
        print((dest/'driver.log').read_text()[-16000:],flush=True);raise SystemExit(label+' failed')
    print('TENSEI_Z2_OK',label,flush=True)
    return json.loads((dest/'samples.json').read_text()) if not extra.get('TENSEI_GATE_ONLY') else None
try:
    vendor(True)
    for k in (1,8,32,64,128):
        for o in (1,2,4):
            run(f'long-{k}-{o}','b2',dict(TENSEI_GATE_ONLY=1,TENSEI_Z2_LONG_GATE=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k,TENSEI_OWNERS=o,TENSEI_MAP_COPY='block256',TENSEI_Z2_WORD_RANGES=1))
    names=['control','words','words-full','words-k32','words-k64','words-k8']
    raw=[]
    for rep in range(8):
        order=names[rep%len(names):]+names[:rep%len(names)]
        if rep>=4:order.reverse()
        block={}
        for name in order:
            block[name]=run(f'opt-{rep}-{name}','b2',dict(TENSEI_ORDER=rep%2,TENSEI_MAP_COPY='block256',TENSEI_Z2_WORD_RANGES=int(name!='control'),TENSEI_SCAN_VEC='full' if name=='words-full' else '128',TENSEI_TRACKED_EPOCH={'words-k32':32,'words-k64':64,'words-k8':8}.get(name,128)))
        raw.append(block)
        (out/'opt-raw.json').write_text(json.dumps(raw,indent=2))
    report={}
    for name in names:
        report[name]={}
        for c in (1,64):
            pairs=[(next(x for x in b[name] if x['concurrency']==c),next(x for x in b['control'] if x['concurrency']==c)) for b in raw]
            report[name][str(c)]={m:dict(absolute=statistics.median(a[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
    print('TENSEI_Z2_OPT',json.dumps(report),flush=True)
    (out/'opt-summary.json').write_text(json.dumps(report,indent=2))
finally:
    vendor(False)
