#!/usr/bin/env python3
"""Public diagnostic: isolate HTTP final flush and persistent connections."""
import http.client,json,statistics,time
import compare as b
app=b.ROOT/'app'
index=app/'public/index.php'
original=index.read_text()
(app/'benchmark-probe.php').write_text((b.ROOT/'php/probe.php').read_text())
scenarios=('__raw','__raw_flush','ping','__buffered','__flushed','__pdo')
probe_paths=[s for s in scenarios if s!='ping']+['__opcache','__phases']
index.write_text(original.replace('<?php', '<?php\nif (in_array(parse_url($_SERVER["REQUEST_URI"],PHP_URL_PATH),'+str(['/'+s for s in probe_paths])+',true)) {require dirname(__DIR__)."/benchmark-probe.php";return;}\n',1))
for s in scenarios:
    b.EXPECTED[s]=b'{"ok":true}';b.METHOD[s]='GET'
def request_sample(s,reuse):
    durations=[];heads=None
    conn=http.client.HTTPConnection('127.0.0.1',18080,timeout=10)
    try:
        for _ in range(12):
            if not reuse:conn.close()
            start=time.perf_counter_ns()
            conn.request('GET','/'+s,headers={'Connection':'keep-alive' if reuse else 'close'})
            r=conn.getresponse()
            assert r.status==200 and r.read()==b'{"ok":true}',s
            durations.append((time.perf_counter_ns()-start)/1e6)
            heads={k:v for k,v in r.getheaders() if k.lower() in ('content-length','transfer-encoding','connection','content-type')}
    finally:conn.close()
    return dict(median_ms=statistics.median(durations[2:]),headers=heads)
rows=[]
try:
    for runtime in ('fpm','franken','phrunner'):
        failed=True
        try:
            b.start(runtime,profile=(runtime=='phrunner'))
            for _ in range(30):b.validate('ping')
            for s in scenarios:
                close=request_sample(s,False)
                keep=request_sample(s,True)
                print('HTTP_FLUSH_PROBE',json.dumps(dict(runtime=runtime,scenario=s,close=close,keepalive=keep)),flush=True)
                for c in (1,25):
                    b.wrk(s,c,1,b.OUT/f'flush-{runtime}-{s}-{c}-warm.txt')
                    result=b.wrk(s,c,2,b.OUT/f'flush-{runtime}-{s}-{c}.txt')
                    row=dict(runtime=runtime,scenario=s,concurrency=c,**result)
                    rows.append(row);print('FLUSH_SAMPLE',json.dumps(row),flush=True)
            b.assert_db()
            failed=False
        finally:b.stop(runtime+'-flush'+('-failed' if failed else ''))
    assert len(rows)==36
    (b.OUT/'flush-diagnostic.json').write_text(json.dumps(rows,indent=2))
    print('HTTP_FLUSH_DIAGNOSTIC_OK',flush=True)
finally:index.write_text(original)
