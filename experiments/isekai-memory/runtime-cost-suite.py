#!/usr/bin/env python3
"""First tranche only: correctness, causal controls, brief balanced screens.
No structural patch selected until these data have been reviewed.
"""
import json,os,pathlib,random,statistics,subprocess,sys
probe,binary,php,app,suite,root=sys.argv[1:]
root=pathlib.Path(root);root.mkdir(parents=True,exist_ok=True)
here=pathlib.Path(__file__).resolve().parent
base={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
status={}
def run(label,cmd,extra,timeout=240):
    folder=root/label;folder.mkdir(parents=True,exist_ok=True)
    log=folder/'run.log';env=dict(base,**{k:str(v) for k,v in extra.items()})
    try:
        with log.open('w') as f:r=subprocess.run(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=timeout)
        ok=r.returncode==0
    except subprocess.TimeoutExpired:ok=False
    status[label]=ok
    lines=log.read_text(errors='replace').splitlines()
    # Full per-window phase records are in the artifacts, not console spam.
    for line in lines:
        if any(x in line for x in ('TENSEI_HTTP_SAMPLE','TENSEI_EPOCH_SYNTHETIC_OK','TENSEI_NATIVE_CENSUS','TENSEI_SCAN_COST','TENSEI_DIAG_COST','TENSEI_HTTP_GATE_ONLY_OK','ISEKAI_OPTIMIZED_SAMPLE','ISEKAI_MEMORY_FAIL','AssertionError','ValueError')):
            print(label,line,flush=True)
    if not ok:print(label,'FAILED','\n'.join(lines[-20:]),flush=True)
    print('TENSEI_COST_STATUS',label,ok,flush=True)
    (root/'status.json').write_text(json.dumps(status,indent=2))
    return ok
def http(label,extra=None,gate=False,owners=4,repeats=1,order=0,seconds=5):
    env=dict(TENSEI_RESET_MODE='tracked-verified' if gate else 'tracked',TENSEI_TRACKED_EPOCH=32,TENSEI_NEUTRAL_BOOT=1,TENSEI_OWNERS=owners,TENSEI_REPEATS=repeats,TENSEI_SECONDS=seconds,TENSEI_ORDER=order)
    if gate:env['TENSEI_GATE_ONLY']=1
    env.update(extra or {})
    return run(label,['python3','-u',str(here/'http-client.py'),binary,php,app,suite,str(root/label)],env)
def rows(label):
    assert status[label]
    return json.loads((root/label/'samples.json').read_text())
def require(ok,label):
    if not ok:raise SystemExit('required control failed: '+label)
# 1, 8, 32, 64, 128 all retain the original byte-exact synthetic gate.
for k in (1,8,32,64,128):
    for owners,worlds in ((1,1),(4,4)):
        label=f'synthetic-k{k}-{owners}x{worlds}'
        require(run(label,[probe,str(worlds),'1024',str(owners)],dict(USE_ZEND_ALLOC=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k)),label)
# Exact copy options and shorter scan vector also see dynamic declarations,
# PCRE, large allocations, aliases, statics, cyclic objects in the native gate.
for name,extra in [('vec64',dict(TENSEI_SCAN_VEC=64)),('vec128',dict(TENSEI_SCAN_VEC=128)),('equal',dict(TENSEI_NATIVE_COPY='equal')),('block256',dict(TENSEI_NATIVE_COPY='block256')),('block4096',dict(TENSEI_NATIVE_COPY='block4096'))]:
    label='synthetic-'+name
    require(run(label,[probe,'4','1024','4'],dict(USE_ZEND_ALLOC=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=32,**extra)),label)
arms={'T':{},'K1':{'TENSEI_TRACKED_EPOCH':1},'K8':{'TENSEI_TRACKED_EPOCH':8},'K64':{'TENSEI_TRACKED_EPOCH':64},'K128':{'TENSEI_TRACKED_EPOCH':128},'vec64':{'TENSEI_SCAN_VEC':64},'vec128':{'TENSEI_SCAN_VEC':128},'equal':{'TENSEI_NATIVE_COPY':'equal'},'block256':{'TENSEI_NATIVE_COPY':'block256'},'block4096':{'TENSEI_NATIVE_COPY':'block4096'}}
valid=[]
for label,extra in arms.items():
    checks=[http(f'gate-{label}-{o}',extra,gate=True,owners=o) for o in (1,4)]
    if all(checks):valid.append(label)
require('T' in valid,'T isolation')
# Census and expensive timing are excluded from throughput selection.
for o in (1,2,4):
    http(f'profile-T-{o}',dict(TENSEI_SCAN_DETAIL=1,TENSEI_NATIVE_CENSUS=1,TENSEI_DETAIL=1),owners=o)
# Matched neutral, stable regime; diagnostic controls never eligible.
# Same SDK/gateway/PHP dispatch, neutral boot and corpus, no rotation.
neutral={'TENSEI_NEUTRAL_CORPUS':1}
controls={'T':neutral,**{f'D{i}':dict(neutral,TENSEI_RESET_MODE='warm-diagnostic',TENSEI_TRACKED_EPOCH='',TENSEI_DIAG_COST=i) for i in range(4)}}
# No epoch setting in diagnostic. The C parser treats absence, not empty, as disabled.
for o in (1,2,4):
    for rep in range(3):
        order=list(controls)
        random.Random(20261215+o*100+rep).shuffle(order)
        for label in order:
            extra=dict(controls[label])
            if label.startswith('D'):extra.pop('TENSEI_TRACKED_EPOCH',None)
            # http() otherwise installs K32; use the low-level runner here.
            env=dict(TENSEI_RESET_MODE='tracked',TENSEI_NEUTRAL_BOOT=1,TENSEI_OWNERS=o,TENSEI_REPEATS=1,TENSEI_SECONDS=5,TENSEI_ORDER=rep%2,**{})
            if label=='T':env['TENSEI_TRACKED_EPOCH']=32
            env.update(extra)
            run(f'causal-{o}-{rep}-{label}',['python3','-u',str(here/'http-client.py'),binary,php,app,suite,str(root/f'causal-{o}-{rep}-{label}')],env)
# Three pairs per variant, alternating AB/BA. Only matched isolated gates.
paired={}
for label in valid:
    if label=='T':continue
    pairs=[]
    for rep in range(3):
        pair={}
        for arm in (('T',label) if rep%2==0 else (label,'T')):
            name=f'screen-{label}-{rep}-{arm}'
            if http(name,arms[arm],order=rep%2):pair[arm]=rows(name)
        pairs.append(pair)
    paired[label]=pairs
# Telemetry overhead and boot-rank rotation are independent controls.
for rep in range(3):
    for label,extra in (('on',{}),('off',{'TENSEI_PHASE_TELEMETRY':0})) if rep%2==0 else (('off',{'TENSEI_PHASE_TELEMETRY':0}),('on',{})):
        http(f'telemetry-{rep}-{label}',extra,order=rep%2)
for rotate in (0,1,2,3):http(f'boot-rank-{rotate}',dict(TENSEI_BOOT_ROTATE=rotate))
# Historical Warm remains a separate contract, not the equivalent denominator.
run('warm-legacy',['python3','-u',str(here.parent/'isekai-tsrm/framework-client.py'),'fixed32-runtime/phrunner','fixed32-cli/php',app,suite,'symfony',str(root/'warm-legacy'),'--tracing','--benchmark','--focused','--legacy'],dict(TENSEI_REPEATS=3,TENSEI_SECONDS=5,TENSEI_PAIRED=1))
report={}
for label,pairs in paired.items():
    result={}
    for c in (1,64):
        ratios=[]
        for pair in pairs:
            if set(pair)!={'T',label}:continue
            x=next(r for r in pair[label] if r['concurrency']==c);y=next(r for r in pair['T'] if r['concurrency']==c)
            ratios.append(x['rps']/y['rps'])
        result[str(c)]=dict(n=len(ratios),ratios=ratios,median=statistics.median(ratios) if ratios else None)
    report[label]=result
(root/'short-pairs.json').write_text(json.dumps(paired,indent=2))
(root/'short-summary.json').write_text(json.dumps(report,indent=2))
print('TENSEI_COST_SHORT_SUMMARY',json.dumps(report),flush=True)
# Report failures rather than manufacture a winner.
if not all(status.values()):raise SystemExit('incomplete first tranche; inspect status.json')
