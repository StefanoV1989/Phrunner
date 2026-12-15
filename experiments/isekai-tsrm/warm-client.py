#!/usr/bin/env python3
"""Warm+Fixed32 main-runtime gate: resident worlds and actual concurrent yields."""
import concurrent.futures
import http.client
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

binary=str(Path(sys.argv[1]).resolve())
adaptive='--adaptive' in sys.argv[2:]
prewarm='--prewarm' in sys.argv[2:]
capacity=4 if '--small' in sys.argv[2:] else 32
assert not prewarm or adaptive
fixture=Path(__file__).with_name("warm-fixture.php").read_text()
with tempfile.TemporaryDirectory() as td:
    root=Path(td);app=root/"app";(app/"public").mkdir(parents=True);(root/"boots").mkdir();(root/"signals").mkdir()
    (app/"public/index.php").write_text(fixture)
    marker=app/".phrunner-generation";marker.write_text("one")
    (root/"php.ini").write_text("max_execution_time=0\nmax_input_time=-1\nopcache.enable=0\nopcache.enable_cli=0\nprecision=14\nvariables_order=GPCS\nsession.use_only_cookies=1\nsession.use_trans_sid=0\nsession.auto_start=0\ndisplay_errors=0\nlog_errors=1\n")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    cfg=root/"server.toml"
    cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads=1\nmax_inflight={capacity}\n[application]\nroot="app"\n[php]\nini="php.ini"\npersistent=true\n')
    if prewarm:
        # Empty section exercises all default values: count=32, prewarm=count,
        # adaptive=true. A smaller explicit count verifies admission.
        cfg.write_text(cfg.read_text()+'[php.isekai]\n'+('count=4\n' if capacity==4 else ''))
    env=dict(os.environ,SAKER_EXPERIMENTAL_FIXED32="1",USE_ZEND_ALLOC="1")
    if adaptive:env["SAKER_ISEKAI_ADAPTIVE"]="1"
    subprocess.run([binary,"--check-config",str(cfg)],env=env,check=True,timeout=15)
    log=root/"server.log"
    with log.open("w+") as output:
        p=subprocess.Popen([binary,"--config",str(cfg)],env=env,stdout=output,stderr=subprocess.STDOUT)
        def call(token,fail=False,expected=200,delay=0):
            c=http.client.HTTPConnection("127.0.0.1",port,timeout=6)
            try:
                c.request("POST",f"/api?token={token}&delay={delay}"+("&fail=1" if fail else ""),f"value=b{token}",{
                    "Content-Type":"application/x-www-form-urlencoded","X-Probe":f"h{token}","Cookie":f"probe=c{token}"})
                r=c.getresponse();body=r.read()
                assert r.status==expected,(token,r.status,body,log.read_text())
                if expected!=200:return
                assert r.headers.get_all("X-Isekai-Token")==[str(token)]
                assert r.headers.get_all("Set-Cookie")==[f"probe=r{token}"]
                value=json.loads(body);assert value["token"]==token
                return value
            finally:c.close()
        def wave(start):
            return [call(start+i) for i in range(32)]
        def ids(w):return [v["boot"] for v in w]
        def files():return {p.name for p in (root/"boots").iterdir()}
        try:
            deadline=time.monotonic()+30
            while "PHrunner listening on" not in log.read_text():
                assert p.poll() is None and time.monotonic()<deadline,log.read_text()
                time.sleep(.02)
            if adaptive:
                startup=files()
                if prewarm:assert len(startup)==capacity and f"ISEKAI_PREWARM_READY owner=0 isekai={capacity} capacity={capacity}" in log.read_text()
                else:assert not startup
                first=wave(100);original=first[0]["boot"]
                assert set(ids(first))=={original} and files()==(startup if prewarm else {original})
                assert set(ids(wave(200)))=={original}
                # All configured Isekai can suspend independently.
                with concurrent.futures.ThreadPoolExecutor(max_workers=capacity) as pool:
                    futures=[pool.submit(call,2000+i,delay=1800) for i in range(capacity)]
                    deadline=time.monotonic()+1.5
                    while not all((root/"signals"/f"{2000+i}.ready").exists() for i in range(capacity)):
                        assert p.poll() is None and time.monotonic()<deadline,log.read_text()
                        time.sleep(.005)
                    assert not any((root/"signals"/f"{2000+i}.done").exists() for i in range(capacity))
                    call(2999,expected=503)
                    concurrent_ids={f.result()["boot"] for f in futures}
                assert len(concurrent_ids)==capacity and original in concurrent_ids and files()==concurrent_ids
                if prewarm:assert concurrent_ids==startup
                assert set(ids(wave(300)))=={original}
                call(500,True,500)
                recovered=wave(600)
                assert len(set(ids(recovered)))==1 and recovered[0]["boot"]!=original
                assert len(files())==capacity+1
                p.send_signal(signal.SIGTERM)
                assert p.wait(timeout=15)==0,log.read_text()
                result=log.read_text()
                assert "ISEKAI_ADAPTIVE_READY" in result and "ISEKAI_WARM_FIXED32_DRAINED" in result and f"peak={capacity}" in result
                assert result.count("SAKER_NATIVE_REQUEST_REJECTED")==1 and "SAKER_NATIVE_RECYCLE" not in result
                print(f"ISEKAI_ADAPTIVE_GATE_OK hot=1 concurrent={capacity} prewarm={len(startup)} isolated_failure=1")
                sys.exit(0)
            first=wave(100);original=ids(first)
            assert len(set(original))==32 and files()==set(original),original
            for start in [200,300,400]:
                assert ids(wave(start))==original,"unexpected rebootstrap during clean reuse"
                assert files()==set(original)
            # Reject one request and rotate only its world. Other 31 boot
            # identities must survive this request's full Zend shutdown.
            call(500,True,500)
            siblings=[call(501+i) for i in range(31)]
            assert ids(siblings)==original[1:]
            recovered=wave(600)
            assert ids(recovered)[1:]==original[1:] and recovered[0]["boot"]!=original[0]
            assert len(files())==33
            # Publish a new generation and verify all 32 independent worlds
            # are lazily rotated, without old/new bootstrap state mixing.
            new=root/"new-marker";new.write_text("two");new.replace(marker)
            # Wait for a real generation observation, not just a sleep.
            for i in range(160):
                v=call(700+i)
                if v["epoch"]=="two":break
                time.sleep(.05)
            else:raise AssertionError("generation watcher did not publish")
            rotated=wave(1000)
            assert all(v["epoch"]=="two" for v in rotated)
            assert len(set(ids(rotated)))==32 and not set(ids(rotated))&set(ids(recovered))
            assert len(files())==65,(len(files()),log.read_text())
            assert ids(wave(1100))==ids(rotated)
            # All 32 resident handlers must suspend at once, without any
            # rebootstrap, response/state crossing or batch barrier.
            def wait_for(test,seconds=5):
                deadline=time.monotonic()+seconds
                while time.monotonic()<deadline:
                    assert p.poll() is None,log.read_text()
                    if test():return
                    time.sleep(.005)
                raise AssertionError(log.read_text())
            def ready(token):return (root/"signals"/f"{token}.ready").exists()
            def done(token):return (root/"signals"/f"{token}.done").exists()
            with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
                futures=[pool.submit(call,2000+i,delay=1800) for i in range(32)]
                wait_for(lambda:all(ready(2000+i) for i in range(32)),1.5)
                assert not any(done(2000+i) for i in range(32))
                call(2999,expected=503)
                concurrent_ids={f.result()["boot"] for f in futures}
            assert concurrent_ids==set(ids(rotated)) and len(files())==65
            # Actual disconnect while suspended, only that generation may
            # be rejected/recycled; keep all 31 siblings resident.
            token=5000
            body=b"value=b5000"
            with socket.create_connection(("127.0.0.1",port),timeout=3) as sock:
                sock.sendall((f"POST /api?token={token}&delay=1800 HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Probe: h{token}\r\nCookie: probe=c{token}\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()+body)
                wait_for(lambda:ready(token))
                sock.shutdown(socket.SHUT_RDWR)
            wait_for(lambda:done(token),1)
            after_disconnect=wave(5100)
            assert len(set(ids(after_disconnect))&set(ids(rotated)))==31
            assert len(files())==66
            # Drain two still-suspended requests on process shutdown.
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                a=pool.submit(call,6001,delay=500);b=pool.submit(call,6002,delay=500)
                wait_for(lambda:ready(6001) and ready(6002))
                p.send_signal(signal.SIGTERM)
                assert a.result()["token"]==6001 and b.result()["token"]==6002
            assert p.wait(timeout=15)==0,log.read_text()
            out=log.read_text();print(out,end="")
            assert "ISEKAI_WARM_FIXED32_DRAINED" in out
            assert "ISEKAI_WARM_FIXED32_READY capacity=32 dispatch=concurrent" in out
            assert "abandoned=1 peak=32" in out,out
            assert "SAKER_NATIVE_RECYCLE" not in out,out
            assert out.count("SAKER_NATIVE_REQUEST_REJECTED")==2,out
            assert out.count("ISEKAI_WARM_SLOT_BOOT slot=")==66,out
            assert out.count("SAKER_PERSISTENT_GENERATION epoch=")==1,out
            print("ISEKAI_WARM_FIXED32_GATE_OK worlds=32 retained=32 rotated=32 concurrent=32 isolated_failure=1 disconnect=1")
        finally:
            if p.poll() is None:p.kill();p.wait()
            if p.returncode!=0:print(log.read_text())
