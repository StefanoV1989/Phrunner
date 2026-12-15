#!/usr/bin/env python3
"""Real main router: independently owned Fixed32 schedulers at 2/4 threads."""
import base64
import concurrent.futures
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time

binary=str(Path(sys.argv[1]).resolve())
owners=int(sys.argv[2])
mode=sys.argv[3]
assert owners in (2,4) and mode in ("classic","warm")
warm=mode=="warm";capacity=owners*32
fixture=Path(__file__).with_name("warm-fixture.php" if warm else "main-fixture.php").read_text()
with tempfile.TemporaryDirectory() as td:
    root=Path(td);app=root/"app";(app/"public").mkdir(parents=True)
    signals=(root if warm else app)/"signals";signals.mkdir()
    boots=root/"boots";boots.mkdir()
    (app/"public/index.php").write_text(fixture)
    marker=app/".phrunner-generation";marker.write_text("one")
    (root/"php.ini").write_text("max_execution_time=0\nmax_input_time=-1\nopcache.enable=0\nopcache.enable_cli=0\nprecision=14\nvariables_order=GPCS\nsession.use_only_cookies=1\nsession.use_trans_sid=0\nsession.auto_start=0\ndisplay_errors=0\nlog_errors=1\n")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    cfg=root/"server.toml"
    cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads={owners}\nmax_inflight={capacity}\n[application]\nroot="app"\n[php]\nini="php.ini"\npersistent={str(warm).lower()}\n')
    env=dict(os.environ,SAKER_EXPERIMENTAL_FIXED32="1",USE_ZEND_ALLOC="1")
    subprocess.run([binary,"--check-config",str(cfg)],env=env,check=True,timeout=15)
    log=root/"server.log"
    with log.open("w+") as output:
        p=subprocess.Popen([binary,"--config",str(cfg)],env=env,stdout=output,stderr=subprocess.STDOUT)
        def wait_for(test,seconds=5):
            deadline=time.monotonic()+seconds
            while time.monotonic()<deadline:
                assert p.poll() is None,log.read_text()
                if test():return
                time.sleep(.005)
            raise AssertionError(log.read_text())
        def ready(t):return (signals/f"{t}.ready").exists()
        def done(t):return (signals/f"{t}.done").exists()
        def headers(t):
            return {"Content-Type":"application/x-www-form-urlencoded","X-Probe":f"h{t}",
                    "Cookie":f"probe=c{t}","Authorization":"Basic "+base64.b64encode(f"user{t}:pass{t}".encode()).decode()}
        def call(t,delay=2000,expected=None):
            c=http.client.HTTPConnection("127.0.0.1",port,timeout=12)
            try:
                c.request("POST",f"/api?token={t}&delay={delay}",f"value=b{t}",headers(t))
                r=c.getresponse();b=r.read()
                expected=expected if expected is not None else (200 if warm else 201)
                assert r.status==expected,(t,r.status,b,log.read_text())
                if expected==503:return
                assert r.headers.get_all("X-Isekai-Token")==[str(t)],(t,r.headers)
                assert r.headers.get_all("Set-Cookie")==[f"probe=r{t}"],(t,r.headers)
                if warm:
                    v=json.loads(b);assert v["token"]==t,(t,v)
                    return v
                assert b==f"start:{t}|end:{t}".encode(),(t,b)
                return t
            finally:c.close()
        def wave(start,while_live=None):
            tokens=range(start,start+capacity)
            with concurrent.futures.ThreadPoolExecutor(max_workers=capacity) as pool:
                fs=[pool.submit(call,t) for t in tokens]
                wait_for(lambda:all(ready(t) for t in tokens),1.8)
                assert not any(done(t) for t in tokens),"all worlds must coexist before first completion"
                call(start+999,0,503)
                if while_live:while_live()
                return [f.result() for f in fs]
        def ids(rows):return {r["boot"] for r in rows}
        prefix="ISEKAI_WARM_FIXED32" if warm else "SAKER_FIXED32_MAIN"
        try:
            wait_for(lambda:"PHrunner listening on" in log.read_text(),30)
            assert len(re.findall(rf"^{prefix}_READY .*owner=\d+$",log.read_text(),re.M))==owners
            first=wave(1000)
            second=wave(2000)
            if warm:
                original=ids(first)
                assert len(original)==capacity and ids(second)==original
                assert {x.name for x in boots.iterdir()}==original
                assert all(v["epoch"]=="one" for v in first+second)
            token=5000
            body=f"value=b{token}".encode()
            h=headers(token)
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                siblings=[pool.submit(call,t,1500) for t in (5001,5002)]
                wait_for(lambda:ready(5001) and ready(5002))
                with socket.create_connection(("127.0.0.1",port),timeout=3) as sock:
                    head=f"POST /api?token={token}&delay=2000 HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                    head+="".join(f"{k}: {v}\r\n" for k,v in h.items())
                    head+=f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
                    sock.sendall(head.encode()+body)
                    wait_for(lambda:ready(token))
                    sock.shutdown(socket.SHUT_RDWR)
                wait_for(lambda:done(token),1)
                for f in siblings:f.result()
            if warm:
                cancelled=(signals/f"{token}.ready").read_text()
                assert cancelled in original
                recovered=wave(6000)
                old=ids(recovered)
                assert len(old)==capacity and original-old=={cancelled} and len(old-original)==1
                assert len(list(boots.iterdir()))==capacity+1
                def deploy():
                    new=root/"new-marker";new.write_text("two");new.replace(marker)
                    wait_for(lambda:"SAKER_PERSISTENT_GENERATION epoch=2" in log.read_text(),1)
                in_flight=wave(7000,deploy)
                assert ids(in_flight)==old and all(v["epoch"]=="one" for v in in_flight)
                rotated=wave(8000)
                assert len(ids(rotated))==capacity and not ids(rotated)&old
                assert all(v["epoch"]=="two" for v in rotated)
                assert ids(wave(9000))==ids(rotated)
                assert len(list(boots.iterdir()))==capacity*2+1
            def stop():p.send_signal(signal.SIGTERM)
            wave(10000,stop)
            assert p.wait(timeout=20)==0,log.read_text()
            out=log.read_text();print(out,end="")
            rows=re.findall(rf"^{prefix}_DRAINED admitted=(\d+) completed=(\d+) abandoned=(\d+) peak=(\d+) owner=(\d+)$",out,re.M)
            assert len(rows)==owners,rows
            parsed=[tuple(map(int,row)) for row in rows]
            assert {r[4] for r in parsed}==set(range(owners)),parsed
            assert all(a==c+b and peak==32 for a,c,b,peak,o in parsed),parsed
            assert sum(r[2] for r in parsed)==1,parsed
            expected_total=capacity*(7 if warm else 3)+3
            assert sum(r[0] for r in parsed)==expected_total,(expected_total,parsed)
            if warm:
                assert "SAKER_NATIVE_RECYCLE" not in out,out
                assert out.count("SAKER_NATIVE_REQUEST_REJECTED")==1,out
                assert out.count("ISEKAI_WARM_SLOT_BOOT slot=")==capacity*2+1,out
                assert out.count("SAKER_PERSISTENT_GENERATION epoch=")==1,out
            print(f"ISEKAI_MULTI_GATE_OK owners={owners} mode={mode} capacity={capacity}")
        finally:
            if p.poll() is None:p.kill();p.wait()
            if p.returncode!=0:print(log.read_text())
