#!/usr/bin/env python3
"""Public synthetic runtime diagnostics. No private comparative report."""
import json,os,statistics,urllib.request
import compare as b
ROOT=b.ROOT
OUT=b.OUT
app=ROOT/'app'
ini=ROOT/'phrunner-bin/php.ini'
original_ini=ini.read_text()
index=app/'public/index.php'
original_index=index.read_text()
routes=app/'routes/api.php'
original_routes=routes.read_text()
assert '<?php' in original_index and '$i<4994' in original_routes
(app/'benchmark-probe.php').write_text((ROOT/'php/probe.php').read_text())
index.write_text(original_index.replace('<?php',"""<?php
if (in_array(parse_url($_SERVER['REQUEST_URI'],PHP_URL_PATH),['/__raw','/__pdo','/__opcache','/__phases'],true)) {
    require dirname(__DIR__).'/benchmark-probe.php';return;
}
""",1))
for name in ('__raw','__pdo'):
    b.EXPECTED[name]=b'{"ok":true}';b.METHOD[name]='GET'
rows=[]
def get(path):
    with urllib.request.urlopen('http://127.0.0.1:18080/'+path,timeout=15) as r:
        assert r.status==200
        return json.load(r)
def artisan(*args):
    return b.output(['docker','run','--rm','--network','host','--user',f'{os.getuid()}:{os.getgid()}',
        '-v',str(app)+':/app','-w','/app','bench-fpm','php','artisan',*args])
def catalog(n):
    routes.write_text(original_routes.replace('$i<4994',f'$i<{n-6}'))
    artisan('route:cache')
    data=json.loads(artisan('route:list','--json'))
    fixture_count=sum(str(x['uri']).lstrip('/').startswith('fixture-') for x in data)
    assert fixture_count==n-6,(fixture_count,n)
    print('CATALOG',n,'actual_routes_including_framework',len(data),'cache_bytes',
          sum(f.stat().st_size for f in (app/'bootstrap/cache').glob('routes-*.php')),flush=True)
def run(runtime,n,native=True,immutable=False):
    label=f'{runtime}-{n}-'+('native' if native else 'direct')+('-immutable' if immutable else '')
    ini.write_text(original_ini.replace('opcache.validate_timestamps=1','opcache.validate_timestamps=0') if immutable else original_ini)
    failed=True
    try:
        b.start(runtime,native=native,profile=(runtime=='phrunner'))
        for _ in range(30):b.validate('ping')
        for _ in range(5):b.validate('user')
        before=get('__opcache')
        phases=[get('__phases') for _ in range(12)]
        phase={k:round(statistics.median(x[k] for x in phases),2) for k in phases[0]}
        print('HTTP_OPCACHE',label,json.dumps(before),flush=True)
        print('HTTP_BOOTSTRAP_PHASES',label,json.dumps(phase),flush=True)
        if runtime=='phrunner':
            for scenario in ('__raw','ping','__pdo','user','search','crud'):
                for c in (1,25):
                    b.validate(scenario)
                    b.wrk(scenario,c,1,OUT/f'diag-{label}-{scenario}-c{c}-warm.txt')
                    s=b.wrk(scenario,c,2,OUT/f'diag-{label}-{scenario}-c{c}.txt')
                    rows.append(dict(label=label,catalog=n,scenario=scenario,concurrency=c,**s))
                    print('PHRUNNER_DIAG',json.dumps(rows[-1]),flush=True)
            print('HTTP_OPCACHE_AFTER',label,json.dumps(get('__opcache')),flush=True)
        b.assert_db()
        failed=False
    finally:
        b.stop(('phrunner' if runtime=='phrunner' and native else 'diag')+'-'+label+('-failed' if failed else ''))
        ini.write_text(original_ini)
try:
    for n in (6,172,5000):
        catalog(n)
        if n==5000:
            for runtime in ('fpm','franken'):run(runtime,n)
        run('phrunner',n)
    run('phrunner',5000,native=False)
    run('phrunner',5000,immutable=True)
    (OUT/'diagnostic.json').write_text(json.dumps(rows,indent=2))
    assert len(rows)==60,len(rows)
    print('PHRUNNER_DIAGNOSTIC_OK',flush=True)
finally:
    ini.write_text(original_ini)
    index.write_text(original_index)
    routes.write_text(original_routes)
