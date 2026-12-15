#!/usr/bin/env python3
"""N1, restricted fixture only, matched control on same patched SDK."""
import json,os,pathlib,statistics,subprocess,sys
probe,binary,php,app,suite,out=sys.argv[1:]
out=pathlib.Path(out);out.mkdir(parents=True,exist_ok=True)
here=pathlib.Path(__file__).resolve().parent
base={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
status={}
def run(label,cmd,env,expect_refusal=False):
    folder=out/label;folder.mkdir(parents=True,exist_ok=True);log=folder/'run.log'
    with log.open('w') as f:
        r=subprocess.run(cmd,env=dict(base,**{k:str(v) for k,v in env.items()}),stdout=f,stderr=subprocess.STDOUT,timeout=240)
    data=log.read_text(errors='replace')
    ok=(r.returncode!=0 and 'TENSEI_PREFIX_REFUSE_RESIZE_OR_FREE' in data) if expect_refusal else r.returncode==0
    for line in data.splitlines():
        if any(x in line for x in ('TENSEI_PREFIX_PROFILE','TENSEI_PREFIX_READY','TENSEI_PREFIX_REFUSE','TENSEI_EPOCH_SYNTHETIC_OK','TENSEI_HTTP_SAMPLE','TENSEI_HTTP_GATE_ONLY_OK','TENSEI_SCAN_COST','ISEKAI_MEMORY_FAIL','AssertionError')):print(label,line,flush=True)
    if not ok:print(data[-16000:],flush=True)
    status[label]=ok;(out/'status.json').write_text(json.dumps(status,indent=2))
    print('TENSEI_PREFIX_STATUS',label,ok,flush=True)
    return ok
def syn(label,owners,worlds,k,prefix=None,negative=False):
    env=dict(USE_ZEND_ALLOC=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k)
    if prefix:env['TENSEI_NATIVE_PREFIX']=prefix
    if negative:env['TENSEI_PREFIX_NEGATIVE']=1
    return run(label,[probe,str(worlds),'1024',str(owners)],env,negative)
def http(label,extra,gate=False,owners=4,order=0):
    env=dict(TENSEI_RESET_MODE='tracked-verified' if gate else 'tracked',TENSEI_TRACKED_EPOCH=32,TENSEI_NEUTRAL_BOOT=1,TENSEI_OWNERS=owners,TENSEI_REPEATS=1,TENSEI_SECONDS=5,TENSEI_ORDER=order)
    if gate:env['TENSEI_GATE_ONLY']=1
    env.update(extra)
    return run(label,['python3','-u',str(here/'http-client.py'),binary,php,app,suite,str(out/label)],env)
if not syn('control-synthetic',4,4,32):raise SystemExit('patched SDK control failed')
arms={'T':{},'constants':{'TENSEI_NATIVE_PREFIX':'constants'},'all':{'TENSEI_NATIVE_PREFIX':'all'}}
eligible=[]
for name in ('constants','all'):
    results=[]
    for k in (1,8,32,64,128):
        for owners,worlds in ((1,1),(4,4)):
            results.append(syn(f'{name}-synthetic-k{k}-{owners}x{worlds}',owners,worlds,k,name))
    if all(results):
        results.append(syn(f'{name}-forbidden-resize',1,1,32,name,True))
        for k in (1,8,32,64,128):
            for owners in (1,4):
                results.append(http(f'gate-{name}-k{k}-{owners}',dict(arms[name],TENSEI_TRACKED_EPOCH=k),True,owners))
    if all(results):eligible.append(name)
for owners in (1,4):
    if not http(f'gate-T-{owners}',{},True,owners):raise SystemExit('control gate failed')
pairs={}
def screen(name,control,candidate):
    pairs[name]=[]
    for rep in range(3):
        pair={}
        for arm in (('T',name) if rep%2==0 else (name,'T')):
            label=f'screen-{name}-{rep}-{arm}'
            if http(label,control if arm=='T' else candidate,order=rep%2):
                pair[arm]=json.loads((out/label/'samples.json').read_text())
        pairs[name].append(pair)
for name in eligible:
    screen(name,{},arms[name])
    http(f'profile-{name}',dict(arms[name],TENSEI_SCAN_DETAIL=1,TENSEI_DETAIL=1))
for name in eligible:
    control=dict(TENSEI_TRACKED_EPOCH=128,TENSEI_SCAN_VEC=128)
    combo=dict(arms[name],**control)
    good=[http(f'gate-combined-{name}-{o}',combo,True,o) for o in (1,4)]
    if all(good):screen('combined-'+name,control,combo)
summary={}
for name,pp in pairs.items():
    summary[name]={}
    for c in (1,64):
        rr=[];cpu=[]
        for pair in pp:
            if set(pair)!={'T',name}:continue
            a=next(x for x in pair[name] if x['concurrency']==c)
            b=next(x for x in pair['T'] if x['concurrency']==c)
            rr.append(a['rps']/b['rps']);cpu.append(a['cpu_us_per_response']/b['cpu_us_per_response'])
        summary[name][str(c)]=dict(n=len(rr),ratios=rr,median=statistics.median(rr) if rr else None,cpu_ratios=cpu,cpu_median=statistics.median(cpu) if cpu else None)
(out/'pairs.json').write_text(json.dumps(pairs,indent=2));(out/'summary.json').write_text(json.dumps(summary,indent=2))
print('TENSEI_PREFIX_SUMMARY',json.dumps(summary),flush=True)
if not eligible or not all(status.values()):raise SystemExit('incomplete N1 proof; no promotion')
