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
kind=os.environ['LARAVEL_SCREEN']
assert kind in ('container','pipeline','routing','neutral-services')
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
path=None;original=candidate=None
if kind in changes:
    relative,sha,edits=changes[kind]
    path=vendor/relative;original=path.read_bytes()
    blob=hashlib.sha1(b'blob '+str(len(original)).encode()+b'\0'+original).hexdigest()
    assert blob==sha,('vendor source mismatch',kind,blob,sha)
    candidate=original.decode()
    for old,new in edits:
        assert candidate.count(old)==1,(kind,old)
        candidate=candidate.replace(old,new)
    candidate=candidate.encode()
def configure(on):
    if path:path.write_bytes(candidate if on else original)
    return dict(TENSEI_LARAVEL_NEUTRAL_SERVICES=int(on and kind=='neutral-services'))
try:
    if path:
        test=here/'laravel-screen-differential.php'
        configure(False)
        before=subprocess.check_output([php,'-n',str(test),str(app)],timeout=60)
        configure(True)
        subprocess.run([php,'-n','-l',str(path)],check=True)
        after=subprocess.check_output([php,'-n',str(test),str(app)],timeout=60)
        assert before and before==after,'differential mismatch'
        print('LARAVEL_SCREEN_DIFFERENTIAL_OK',kind,flush=True)
    for on in (False,True):
        extra=configure(on)
        for k in (1,128):
            for o in (1,4):
                run(f'gate-{int(on)}-{k}-{o}','combined',False,dict(gate(k,o),**extra))
    raw=[]
    for block in range(6):
        rows={}
        for on in ((False,True) if block%2==0 else (True,False)):
            extra=configure(on);name='candidate' if on else 'control'
            rows[name]=run(f'pair-{block}-{name}','combined',False,dict(extra,TENSEI_Z27_HOLDOUT=1,TENSEI_ORDER=block%2))
        raw.append(rows)
        (out/'raw.json').write_text(json.dumps(raw,indent=2))
    report={}
    for c in (1,64):
        pairs=[(next(x for x in b['candidate'] if x['concurrency']==c),next(x for x in b['control'] if x['concurrency']==c)) for b in raw]
        report[str(c)]={m:dict(control=statistics.median(b[m] for a,b in pairs),candidate=statistics.median(a[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
    if kind=='neutral-services':
        for on in (False,True):
            run(f'profile-{int(on)}','combined',False,dict(configure(on),TENSEI_DETAIL=1,TENSEI_Z27_HOLDOUT=1,TENSEI_SECONDS=5))
    print('TENSEI_LARAVEL_SCREEN_RESULT',kind,json.dumps(report),flush=True)
    (out/'summary.json').write_text(json.dumps(report,indent=2))
finally:
    configure(False)
    if path:assert path.read_bytes()==original
