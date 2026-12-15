#!/usr/bin/env python3
"""Opt-in separate experiment. Invalid gates never become throughput results."""
import json,math,os,pathlib,random,statistics,subprocess,sys
probe,binary,php,app,suite,root=sys.argv[1:]
root=pathlib.Path(root);root.mkdir(parents=True,exist_ok=True)
here=pathlib.Path(__file__).resolve().parent
base=os.environ.copy()
for key in ('TENSEI_TRACKED_EPOCH','TENSEI_NEUTRAL_BOOT','TENSEI_GATE_ONLY','TENSEI_DETAIL','TENSEI_OWNERS','TENSEI_DIAGNOSTIC_NO_ACCEL'):
    base.pop(key,None)
status={}
def execute(label,cmd,extra,timeout=240):
    folder=root/label;folder.mkdir(parents=True,exist_ok=True)
    env=dict(base,**{k:str(v) for k,v in extra.items()})
    log=folder/'run.log'
    try:
        with log.open('w') as f:
            r=subprocess.run(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=timeout)
        ok=r.returncode==0
    except subprocess.TimeoutExpired:ok=False
    status[label]=ok
    # Keep raw logs; print focused evidence from every independent run.
    lines=log.read_text(errors='replace').splitlines()
    for line in lines:
        if any(k in line for k in ('TENSEI_HTTP_SAMPLE','TENSEI_EPOCH_PROFILE','TENSEI_TRACKED_PROFILE','TENSEI_PHP_DETAIL','TENSEI_DETAIL_STEP','ISEKAI_OPTIMIZED_SAMPLE','ISEKAI_MEMORY_FAIL','TENSEI_EPOCH_SYNTHETIC_OK','TENSEI_HTTP_GATE_ONLY_OK','TENSEI_HTTP_BENCH_OK','AssertionError')):
            print(label,line,flush=True)
    if not ok:print(label,'FAILED', '\n'.join(lines[-15:]),flush=True)
    print('TENSEI_EPOCH_STATUS',label,ok,flush=True)
    (root/'status.json').write_text(json.dumps(status,indent=2))
    return ok
def http(label,mode,k=0,neutral=0,gate=False,owners=4,detail=False,repeats=2,seconds=5,order=0):
    env=dict(TENSEI_RESET_MODE=mode,TENSEI_OWNERS=owners,TENSEI_NEUTRAL_BOOT=neutral,TENSEI_REPEATS=repeats,TENSEI_SECONDS=seconds,TENSEI_ORDER=order)
    if k:env['TENSEI_TRACKED_EPOCH']=k
    if gate:env['TENSEI_GATE_ONLY']=1
    if detail:env['TENSEI_DETAIL']=1
    return execute(label,['python3','-u',str(here/'http-client.py'),binary,php,app,suite,str(root/label)],env)
def warm(label,order=0,seconds=15):
    return execute(label,['python3','-u',str(here.parent/'isekai-tsrm/framework-client.py'),'fixed32-runtime/phrunner','fixed32-cli/php',app,suite,'symfony',str(root/label),'--tracing','--benchmark','--focused','--legacy'],dict(TENSEI_REPEATS=1,TENSEI_SECONDS=seconds,TENSEI_ORDER=order,TENSEI_PAIRED=1))
def rows(label):
    assert status[label]
    data=json.loads((root/label/'samples.json').read_text())
    return {str(c):statistics.mean(x['rps'] for x in data if x['concurrency']==c) for c in (1,64)}
# Validate independent synthetic K values and multiple worlds. A failed
# kernel feature or test cannot suppress the non-epoch control arms.
synthetic={}
for k in (1,8,32):
    outcomes=[]
    for owners,worlds in ((1,1),(4,4)):
        outcomes.append(execute(f'synthetic-k{k}-{owners}x{worlds}',[probe,str(worlds),'1024',str(owners)],dict(USE_ZEND_ALLOC=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k)))
    synthetic[k]=all(outcomes)
arms={'resident':('resident',0,0),'resident-neutral':('resident',0,1),'tracked-control':('tracked',0,0),'cow':('cow',0,0),'diagnostic':('warm-diagnostic',0,0),'block':('resident-block',0,0),'bulk':('resident-bulk',0,0),'disposable':('disposable',0,0)}
for k in (1,8,32):
    for neutral in (0,1):arms[f'k{k}'+('-neutral' if neutral else '')]=('tracked',k,neutral)
screen={}
for label,(mode,k,neutral) in arms.items():
    if k and not synthetic[k]:continue
    if mode!='warm-diagnostic':
        gate_mode='tracked-verified' if mode=='tracked' else mode
        checks=[http(f'gate-{label}-{o}',gate_mode,k,neutral,gate=True,owners=o) for o in (1,4)]
        if not all(checks):continue
    # Dedicated detailed profiles, never used for selecting the candidate.
    if label in ('resident','resident-neutral','k1','k8','k32','k1-neutral','k8-neutral','k32-neutral'):
        http('detail-'+label,mode,k,neutral,detail=True,repeats=1)
    if http('screen-'+label,mode,k,neutral):
        screen[label]=rows('screen-'+label)
print('TENSEI_EPOCH_SCREEN',json.dumps(screen),flush=True)
(root/'screen.json').write_text(json.dumps(screen,indent=2))
if 'resident' not in screen:raise SystemExit('resident control invalid; no comparative conclusion')
candidates=[a for a in screen if a.startswith('k') or a=='resident-neutral']
if not candidates:raise SystemExit('no verified epoch/neutral candidate')
winner=max(candidates,key=lambda a:screen[a]['64'])
print('TENSEI_EPOCH_CANDIDATE',winner,flush=True)
mode,k,neutral=arms[winner]
pairs=[]
# Seven paired repetitions, three arms interleaved with reversed order.
# Legacy Warm is a historical contract reference, not equivalent SAPI.
for i in range(7):
    order=('resident','candidate','warm') if i%2==0 else ('warm','candidate','resident')
    names={}
    for arm in order:
        label=f'pair-{i}-{arm}'
        ok=warm(label,i%2) if arm=='warm' else http(label,mode,k,neutral,repeats=1,seconds=15,order=i%2) if arm=='candidate' else http(label,'resident',repeats=1,seconds=15,order=i%2)
        if ok:names[arm]=rows(label)
    pairs.append(names)
    (root/'pairs.json').write_text(json.dumps(pairs,indent=2))
def interval(values):
    # Deterministic percentile bootstrap of median paired ratios; with n=7
    # treat intervals as approximate, never as production guarantees.
    rng=random.Random(20261215)
    b=sorted(statistics.median(rng.choices(values,k=len(values))) for _ in range(5000))
    return [b[124],b[4874]]
report={'candidate':winner,'screen':screen,'paired':{}}
for ref in ('resident','warm'):
    for c in ('1','64'):
        v=[p['candidate'][c]/p[ref][c] for p in pairs if 'candidate' in p and ref in p]
        if v:report['paired'][ref+'-C'+c]=dict(n=len(v),ratios=v,median=statistics.median(v),min=min(v),max=max(v),interval=interval(v))
print('TENSEI_EPOCH_PAIRED',json.dumps(report),flush=True)
(root/'paired-summary.json').write_text(json.dumps(report,indent=2))
if any(len([p for p in pairs if a in p and 'candidate' in p])!=7 for a in ('resident','warm')):
    raise SystemExit('incomplete paired confirmation')
