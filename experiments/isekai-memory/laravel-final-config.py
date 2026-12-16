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

import hashlib
php=str(root/'combined/php/bin/php')
vendor=app/'vendor/laravel/framework/src/Illuminate'
changes={
 'container':('Container/Container.php','28dfb720cab96e6e9ce3fe5e0b6e866ab345507e',[
  ('        $seen = [];\n\n        while (isset($this->aliases[$abstract])) {','        if (! isset($this->aliases[$abstract])) {\n            return $abstract;\n        }\n\n        $seen = [];\n\n        while (isset($this->aliases[$abstract])) {'),
  ('    protected function getCallbacksForType($abstract, $object, array $callbacksPerType)\n    {\n        $results = [];','    protected function getCallbacksForType($abstract, $object, array $callbacksPerType)\n    {\n        if ($callbacksPerType === []) {\n            return [];\n        }\n\n        $results = [];')]),
 'pipeline':('Pipeline/Pipeline.php','fd85862f7056f058a48ee230ab98663b0d9b3b21',[
  ("        [$name, $parameters] = array_pad(explode(':', $pipe, 2), 2, null);","        if (is_string($pipe) && ! str_contains($pipe, ':')) {\n            return [$pipe, []];\n        }\n\n        [$name, $parameters] = array_pad(explode(':', $pipe, 2), 2, null);"),
  ('                        $parameters = array_merge([$passable, $stack], $parameters);','                        $parameters = $parameters === [] ? [$passable, $stack] : array_merge([$passable, $stack], $parameters);')]),
 'routing':('Routing/Router.php','4d48a5afe96f177a216e79bb5c2a8520bd8132d0',[
  ('    public function resolveMiddleware(array $middleware, array $excluded = [])\n    {\n        $excluded = $excluded === []','    public function resolveMiddleware(array $middleware, array $excluded = [])\n    {\n        if ($middleware === [] && $excluded === []) {\n            return $this->sortMiddleware(new Collection([]));\n        }\n\n        $excluded = $excluded === []')])
}

# Reuse prior completed neutral pairs even though optional profiling failed.
previous=pathlib.Path(os.environ['LARAVEL_PREVIOUS_NEUTRAL'])/'neutral-services/raw.json'
old=json.loads(previous.read_text())
assert len(old)==6
def pair_summary(raw,a,b):
    report={}
    for c in (1,64):
        pairs=[(next(x for x in block[a] if x['concurrency']==c),next(x for x in block[b] if x['concurrency']==c)) for block in raw]
        report[str(c)]={m:dict(control=statistics.median(y[m] for x,y in pairs),candidate=statistics.median(x[m] for x,y in pairs),ratio=statistics.median(x[m]/y[m] for x,y in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
    return report
prior=pair_summary(old,'candidate','control')
print('LARAVEL_RECOVERED_NEUTRAL_RESULT',json.dumps(prior),flush=True)
(out/'previous-neutral-summary.json').write_text(json.dumps(prior,indent=2))
relative,sha,edits=changes['routing']
path=vendor/relative;original=path.read_bytes()
assert hashlib.sha1(b'blob '+str(len(original)).encode()+b'\0'+original).hexdigest()==sha
candidate=original.decode()
for before,after in edits:
    assert candidate.count(before)==1
    candidate=candidate.replace(before,after)
candidate=candidate.encode()
arms={'control':(False,False),'routing':(True,False),'neutral':(False,True),'combined':(True,True)}
def configure(name):
    routing,neutral=arms[name]
    path.write_bytes(candidate if routing else original)
    return dict(TENSEI_LARAVEL_NEUTRAL_SERVICES=int(neutral))
try:
    test=here/'laravel-screen-differential.php'
    configure('control')
    before=subprocess.check_output([php,'-n',str(test),str(app)],timeout=60)
    configure('routing')
    subprocess.run([php,'-n','-l',str(path)],check=True)
    after=subprocess.check_output([php,'-n',str(test),str(app)],timeout=60)
    assert before and before==after
    for name in arms:
        extra=configure(name)
        for k in (1,128):
            for o in (1,4):
                run(f'gate-{name}-{k}-{o}','combined',False,dict(gate(k,o),**extra))
    # Profiling is a separate untimed-for-selection pass; fail closed on missing metrics.
    for name in ('control','neutral'):
        run(f'profile-{name}','combined',False,dict(configure(name),TENSEI_DETAIL=1,TENSEI_Z27_HOLDOUT=1,TENSEI_SECONDS=5))
        log=(out/f'profile-{name}'/'tensei.log').read_text()
        assert log.count('TENSEI_PHP_DETAIL calls=')==4,'missing per-owner PHP metrics'
    names=list(arms);raw=[]
    for block in range(6):
        order=names[block%4:]+names[:block%4]
        if block>=4:order.reverse()
        rows={}
        for name in order:
            rows[name]=run(f'pair-{block}-{name}','combined',False,dict(configure(name),TENSEI_Z27_HOLDOUT=1,TENSEI_ORDER=block%2))
        raw.append(rows)
        (out/'raw.json').write_text(json.dumps(raw,indent=2))
    report={name:pair_summary(raw,name,'control') for name in names}
    # Conservative screening selection, not release promotion. At least 2% paired
    # C64 RPS gain and 1% CPU reduction, without >2% C1 RPS loss or >5% p99 increase.
    eligible=[name for name in names[1:] if report[name]['64']['rps']['ratio']>=1.02 and report[name]['64']['cpu_us_per_response']['ratio']<=.99 and report[name]['1']['rps']['ratio']>=.98 and all(report[name][c]['p99_ms']['ratio']<=1.05 for c in ('1','64'))]
    selected=max(eligible,key=lambda name:report[name]['64']['rps']['ratio']) if eligible else 'control'
    result=dict(selected=selected,eligible=eligible,report=report,previous_neutral=prior)
    print('LARAVEL_FINAL_CONFIG_RESULT',json.dumps(result),flush=True)
    (out/'summary.json').write_text(json.dumps(result,indent=2))
finally:
    configure('control')
    assert path.read_bytes()==original
