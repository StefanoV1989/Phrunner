#!/usr/bin/env python3
"""N2 exact-copy screening + Z0/F0 causal profiles; no invasive Z1 yet."""
import json,os,pathlib,statistics,subprocess,sys
from f0_profile import patched
probe,binary,php,app,suite,out=sys.argv[1:]
php=str(pathlib.Path(php).resolve())
out=pathlib.Path(out);out.mkdir(parents=True,exist_ok=True)
here=pathlib.Path(__file__).resolve().parent
base={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
status={}
def run(label,cmd,env,timeout=240):
    folder=out/label;folder.mkdir(parents=True,exist_ok=True)
    with (folder/'run.log').open('w') as f:
        r=subprocess.run(cmd,env=dict(base,**{k:str(v) for k,v in env.items()}),stdout=f,stderr=subprocess.STDOUT,timeout=timeout)
    ok=r.returncode==0
    data=(folder/'run.log').read_text(errors='replace')
    for line in data.splitlines():
        if any(x in line for x in ('TENSEI_HTTP_SAMPLE','TENSEI_PREFIX_PROFILE','TENSEI_MAP_PROFILE','TENSEI_MM_BIN','TENSEI_MM_DENSITY','TENSEI_F0 ','TENSEI_EPOCH_SYNTHETIC_OK','TENSEI_HTTP_GATE_ONLY_OK','ISEKAI_MEMORY_FAIL','AssertionError','TENSEI_PHP_DETAIL')):
            print(label,line,flush=True)
    if not ok:print(data[-20000:],flush=True)
    status[label]=ok;(out/'status.json').write_text(json.dumps(status,indent=2))
    print('TENSEI_NEXT_STATUS',label,ok,flush=True)
    return ok
def syn(label,k,copy,owners,worlds,extra=None):
    return run(label,[probe,str(worlds),'1024',str(owners)],dict(USE_ZEND_ALLOC=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k,TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC=128,TENSEI_MAP_COPY=copy,**(extra or {})))
def http(label,extra=None,gate=False,owners=4,order=0,seconds=5,diag=False):
    env=dict(TENSEI_RESET_MODE='tracked-verified' if gate else 'tracked',TENSEI_TRACKED_EPOCH=128,TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC=128,TENSEI_NEUTRAL_BOOT=1,TENSEI_OWNERS=owners,TENSEI_REPEATS=1,TENSEI_SECONDS=seconds,TENSEI_ORDER=order)
    if diag:
        for k in ('TENSEI_TRACKED_EPOCH','TENSEI_NATIVE_PREFIX'):env.pop(k)
        env.update(TENSEI_RESET_MODE='warm-diagnostic',TENSEI_DIAG_COST=0,TENSEI_NEUTRAL_CORPUS=1)
    if gate:env['TENSEI_GATE_ONLY']=1
    env.update(extra or {})
    return run(label,['python3','-u',str(here/'http-client.py'),binary,php,app,suite,str(out/label)],env)
# Retain full-byte per-request gate, every K. Compare on same patched SDK.
valid=[]
for mode in ('full','equal','block256','block4096'):
    checks=[]
    for k in (1,8,32,64,128):
        for owners,worlds in ((1,1),(4,4)):
            checks.append(syn(f'syn-{mode}-k{k}-{owners}x{worlds}',k,mode,owners,worlds))
        for o in (1,4):
            checks.append(http(f'gate-{mode}-k{k}-{o}',dict(TENSEI_MAP_COPY=mode,TENSEI_TRACKED_EPOCH=k),True,o))
    if all(checks):valid.append(mode)
if 'full' not in valid:raise SystemExit('control failed')
# Confirm observer path in native tests, with no allocator semantic changes.
if not syn('z0-synthetic',32,'full',4,4,dict(TENSEI_MM_CENSUS=1,TENSEI_MAP_CENSUS=1)):raise SystemExit('allocator census synthetic failed')
for o in (1,4):
    http(f'n2-census-{o}',dict(TENSEI_MAP_CENSUS=1,TENSEI_SCAN_DETAIL=1,TENSEI_DETAIL=1),owners=o)
    for k in (1,32,128):
        http(f'z0-k{k}-{o}',dict(TENSEI_TRACKED_EPOCH=k,TENSEI_MM_CENSUS=1,TENSEI_MAP_CENSUS=1),owners=o)
# RPS selection excludes instrumented runs. Three balanced 5s pairs.
pairs={}
for mode in valid:
    if mode=='full':continue
    pp=[]
    for rep in range(3):
        pair={}
        for arm in (('full',mode) if rep%2==0 else (mode,'full')):
            label=f'screen-{mode}-{rep}-{arm}'
            if http(label,dict(TENSEI_MAP_COPY=arm),order=rep%2):
                pair[arm]=json.loads((out/label/'samples.json').read_text())
        pp.append(pair)
    pairs[mode]=pp
report={}
for mode,pp in pairs.items():
    report[mode]={}
    for c in (1,64):
        r=[];cpu=[]
        for pair in pp:
            if set(pair)!={'full',mode}:continue
            a=next(x for x in pair[mode] if x['concurrency']==c)
            b=next(x for x in pair['full'] if x['concurrency']==c)
            r.append(a['rps']/b['rps']);cpu.append(a['cpu_us_per_response']/b['cpu_us_per_response'])
        report[mode][str(c)]=dict(n=len(r),ratios=r,median=statistics.median(r) if r else None,cpu_median=statistics.median(cpu) if cpu else None)
(out/'map-pairs.json').write_text(json.dumps(pairs,indent=2))
(out/'map-summary.json').write_text(json.dumps(report,indent=2))
print('TENSEI_NEXT_SUMMARY',json.dumps(report),flush=True)
# Same gateway + PHP dispatcher, normal Symfony reset vs T. Neutral only.
# Not a product-equivalent or isolated Warm result; legacy remains separate.
for o in (1,4):
    for i in range(3):
        for arm in (('T','D0') if i%2==0 else ('D0','T')):
            http(f'common-neutral-{o}-{i}-{arm}',dict(TENSEI_NEUTRAL_CORPUS=1),owners=o,order=i%2,diag=arm=='D0')
# F0 patch never used for timed selection; restore vendor in finally.
with patched(app,out,php):
    for o in (1,4):
        for arm in ('D0','T'):
            http(f'f0-{o}-{arm}',dict(TENSEI_F0=1,TENSEI_DETAIL=1,TENSEI_NEUTRAL_CORPUS=1),owners=o,diag=arm=='D0')
if not all(status.values()):raise SystemExit('incomplete next tranche; inspect status')
