#!/usr/bin/env python3
"""Real synchronous PDO/libpq lease gate. No synthetic SQL or async DB shim."""
import concurrent.futures, http.client, json, os, re, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

binary=str(Path(sys.argv[1]).resolve()); owners=int(sys.argv[2])
assert owners in (1,4)
with tempfile.TemporaryDirectory() as td:
    root=Path(td); app=root/'app'; (app/'public').mkdir(parents=True); (root/'signals').mkdir()
    (app/'public/index.php').write_text(Path(__file__).with_name('sync-pg-fixture.php').read_text())
    # Required by the real persistent configuration and generation watcher.
    (app/'.phrunner-generation').write_text('one')
    (root/'php.ini').write_text('max_execution_time=0\nmax_input_time=-1\nopcache.enable=0\nopcache.enable_cli=0\nvariables_order=GPCS\ndisplay_errors=0\nlog_errors=1\n')
    with socket.socket() as s:
        s.bind(('127.0.0.1',0)); port=s.getsockname()[1]
    cfg=root/'server.toml'
    cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads={owners}\nmax_inflight={32*owners}\n[application]\nroot="app"\n[php]\nini="php.ini"\npersistent=true\n')
    env=dict(os.environ,SAKER_EXPERIMENTAL_FIXED32='1',SAKER_EXPERIMENTAL_FIXED32_PG_POOL='1',USE_ZEND_ALLOC='1',
        PHRUNNER_PG_POOL_DSN='host=127.0.0.1 port=5432 dbname=isekai user=isekai password=isekai-ci-password sslmode=disable connect_timeout=5',
        PHRUNNER_PG_POOL_SIZE='2',PHRUNNER_NATIVE_PG_KEEPALIVE_SECONDS='0')
    log=root/'server.log'
    subprocess.run([binary,'--check-config',str(cfg)],env=env,check=True,timeout=15)
    with log.open('w+') as out:
        p=subprocess.Popen([binary,'--config',str(cfg)],env=env,stdout=out,stderr=subprocess.STDOUT)
        def call(action,token=0):
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=10)
            try:
                c.request('GET',f'/api?action={action}&token={token}')
                r=c.getresponse(); body=r.read()
                assert r.status==200,(action,token,r.status,body,log.read_text()[-6000:])
                return json.loads(body)
            finally:c.close()
        def wait_for(check,seconds=5):
            deadline=time.monotonic()+seconds
            while time.monotonic()<deadline:
                assert p.poll() is None,log.read_text()
                if check():return
                time.sleep(.005)
            raise AssertionError(log.read_text()[-6000:])
        def marker(token,suffix):return root/'signals'/f'{token}.{suffix}'
        try:
            wait_for(lambda:'PHrunner listening on' in log.read_text(),30)
            first=call('setup')['pid']
            # Reuse the same physical session across distinct resident worlds.
            rows=[call('clean',i) for i in range(1,33)]
            assert all(r['pid']==first for r in rows),rows
            assert len({r['boot'] for r in rows})>=8,rows
            assert call('bad')=={'rejected':True}
            # Two worlds retain distinct leases through suspension. A third
            # must fail fast rather than block the owner that can release it.
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                a=ex.submit(call,'hold',101); b=ex.submit(call,'hold',102)
                wait_for(lambda:all(marker(t,'ready').exists() for t in (101,102)),1.5)
                ids={int(marker(t,'ready').read_text()) for t in (101,102)}
                assert len(ids)==2 and first in ids,ids
                start=time.monotonic()
                assert call('saturated')=={'rejected':True}
                assert time.monotonic()-start<1.2,'checkout blocked the owner'
                assert not a.done() and not b.done(),'leases already released'
                assert {a.result()['pid'],b.result()['pid']}==ids
            assert all(call('clean',i)['pid'] in ids for i in range(40,72))
            # Drop an actual HTTP connection while its PDO transaction is live.
            with socket.create_connection(('127.0.0.1',port),timeout=3) as s:
                s.sendall(b'GET /api?action=hold&token=201 HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n')
                wait_for(lambda:marker(201,'ready').exists())
                s.shutdown(socket.SHUT_RDWR)
            wait_for(lambda:marker(201,'done').exists(),1.2)
            # Hold both physical sessions again: cancelled lease must be
            # available and reset, not merely replaced by a direct connection.
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                a=ex.submit(call,'hold',301);b=ex.submit(call,'hold',302)
                wait_for(lambda:all(marker(t,'ready').exists() for t in (301,302)),1.5)
                assert {int(marker(t,'ready').read_text()) for t in (301,302)}==ids
                p.send_signal(signal.SIGTERM)
                assert {a.result()['pid'],b.result()['pid']}==ids
        finally:
            if p.poll() is None:p.send_signal(signal.SIGTERM)
            try:p.wait(timeout=20)
            except subprocess.TimeoutExpired:p.kill();p.wait();raise
            out.flush();print(log.read_text()[-14000:],flush=True)
        assert p.returncode==0,p.returncode
    data=log.read_text()
    m=re.search(r'POSTGRES_LIBPQ_POOL_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) saturated=(\d+) drained=true',data)
    assert m and int(m[1])==2 and int(m[2])>=64 and int(m[3])>=int(m[2]) and int(m[4])==0 and int(m[5])>=1,data[-6000:]
    drains=re.findall(r'ISEKAI_WARM_FIXED32_DRAINED admitted=(\d+) completed=(\d+) abandoned=(\d+) peak=(\d+) owner=(\d+)',data)
    assert len(drains)==owners and sum(int(d[2]) for d in drains)==1 and all(int(d[0])==int(d[1])+int(d[2]) for d in drains),drains
    print(f'ISEKAI_SYNC_PG_GATE_OK owners={owners} physical=2 exclusive rollback reset saturation cancellation drain',flush=True)
