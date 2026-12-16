#!/usr/bin/env python3
"""Z2 reference screening: same runner, separate immutable SDKs, explicit flags."""
import json, os, pathlib, statistics, subprocess, sys
root, app, suite, output = map(lambda p:pathlib.Path(p).resolve(),sys.argv[1:])
output.mkdir(parents=True,exist_ok=True)
here=pathlib.Path(__file__).resolve().parent
base={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
flags=dict(TENSEI_RESET_MODE='tracked',TENSEI_TRACKED_EPOCH='128',TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC='128',TENSEI_NEUTRAL_BOOT='1',TENSEI_MAP_COPY='full',TENSEI_OWNERS='4',TENSEI_REPEATS='1',TENSEI_SECONDS='10',TENSEI_MM_SPLIT='0',TENSEI_MM_EXACT='0',TENSEI_MM_CENSUS='0')
arms={'B0':'b0','AA':'b0','B1':'b1'}
raw=[]
for rep in range(8):
    names=list(arms)
    names=names[rep%3:]+names[:rep%3]
    if rep>=4:names.reverse()
    block={}
    for arm in names:
        build=root/arms[arm]
        dest=output/f'{rep}-{arm}'
        dest.mkdir()
        env=dict(base,**flags,TENSEI_ORDER=str(rep%2))
        (dest/'flags.json').write_text(json.dumps({k:v for k,v in env.items() if k.startswith('TENSEI_')},indent=2))
        with (dest/'driver.log').open('w') as log:
            p=subprocess.run([sys.executable,'-u',str(here/'http-client.py'),str(build/'target/release/tensei-http-probe'),str(build/'php/bin/php'),str(app),str(suite),str(dest)],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=240)
        if p.returncode:
            print((dest/'driver.log').read_text()[-20000:],flush=True)
            raise SystemExit(f'{arm} failed')
        block[arm]=json.loads((dest/'samples.json').read_text())
    raw.append(block)
    (output/'raw.json').write_text(json.dumps(raw,indent=2))
report={}
for arm in ('AA','B1'):
    report[arm]={}
    for c in (1,64):
        pairs=[(next(x for x in b[arm] if x['concurrency']==c),next(x for x in b['B0'] if x['concurrency']==c)) for b in raw]
        ratios={m:[a[m]/b[m] for a,b in pairs] for m in ('rps','cpu_us_per_response','p99_ms')}
        report[arm][str(c)]={m:dict(median=statistics.median(v),pairs=v) for m,v in ratios.items()}
(output/'summary.json').write_text(json.dumps(report,indent=2))
print('TENSEI_Z2_REFERENCE',json.dumps(report),flush=True)
if any(abs(report['AA'][str(c)][m]['median']-1)>limit for c in (1,64) for m,limit in [('cpu_us_per_response',.02),('p99_ms',.05)]):
    print('TENSEI_Z2_AA_INCONCLUSIVE',flush=True)
