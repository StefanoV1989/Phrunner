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
php=str(root/'combined/php/bin/php')
# Laravel 13.47.0 and the validated Symfony fixture both resolve HttpFoundation 8.2.2.
# Do not apply a guessed transformation to any other source.
source=(here/'runtime-next-suite.py').read_text()
scope=dict(pathlib=pathlib,subprocess=subprocess,json=json,app=app,out=out,php=php)
start=source.index('f1_old=')
end=source.index('try:\n    f1_write(False)',start)
exec(source[start:end],scope)
write=scope['f1_write'];diff=scope['f1_differential']
test=scope['f1_test'];original_test=test.read_text()
try:
    proof={}
    for cls in ('Symfony\\Component\\HttpFoundation\\Request','Illuminate\\Http\\Request'):
        test.write_text(original_test.replace('use Symfony\\Component\\HttpFoundation\\Request;',f'use {cls};'))
        write(False)
        expected=diff()
        write(True)
        subprocess.run([php,'-n','-l',str(scope['f1_path'])],check=True)
        actual=diff()
        assert expected and actual==expected,('F1 differential failed',cls)
        proof[cls]=scope['hashlib'].sha256(actual).hexdigest()
        print('TENSEI_LARAVEL_F1_DIFFERENTIAL_OK',cls,flush=True)
    (out/'f1-proof.json').write_text(json.dumps(dict(original=scope['hashlib'].sha256(scope['f1_original']).hexdigest(),candidate=scope['hashlib'].sha256(scope['f1_candidate']).hexdigest(),differentials=proof),indent=2))
    for candidate in (False,True):
        write(candidate)
        for k in (1,128):
            for o in (1,4):
                run(f'gate-f1-{int(candidate)}-{k}-{o}','combined',False,gate(k,o))
    raw=[]
    for block in range(6):
        rows={}
        for candidate in ((False,True) if block%2==0 else (True,False)):
            write(candidate)
            name='f1' if candidate else 'control'
            rows[name]=run(f'pair-{block}-{name}','combined',False,dict(TENSEI_Z27_HOLDOUT=1,TENSEI_ORDER=block%2))
        raw.append(rows)
        (out/'raw.json').write_text(json.dumps(raw,indent=2))
    report={}
    for c in (1,64):
        pairs=[(next(x for x in b['f1'] if x['concurrency']==c),next(x for x in b['control'] if x['concurrency']==c)) for b in raw]
        report[str(c)]={m:dict(control=statistics.median(b[m] for a,b in pairs),candidate=statistics.median(a[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
    print('TENSEI_LARAVEL_F1_RESULT',json.dumps(report),flush=True)
    (out/'summary.json').write_text(json.dumps(report,indent=2))
finally:
    write(False)
    assert scope['f1_path'].read_bytes()==scope['f1_original']
