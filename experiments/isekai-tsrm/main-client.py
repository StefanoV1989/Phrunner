#!/usr/bin/env python3
"""Use the actual phrunner router and NativeRequest/NativeResponse dispatch."""
import base64
import concurrent.futures
import http.client
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

binary=str(Path(sys.argv[1]).resolve())
fixture=Path(__file__).with_name("main-fixture.php").read_text()
with tempfile.TemporaryDirectory() as d:
    workspace=Path(d)
    # The real runtime requires trusted PHP configuration outside app root.
    root=workspace/"app"
    root.mkdir()
    (root/"public").mkdir()
    (root/"signals").mkdir()
    (root/"public/index.php").write_text(fixture)
    (root/"public/static.txt").write_text("static-ok")
    (workspace/"php.ini").write_text("max_execution_time=0\nmax_input_time=-1\nopcache.enable=0\nopcache.enable_cli=0\nvariables_order=GPCS\ndisplay_errors=0\nlog_errors=1\n")
    with socket.socket() as s:
        s.bind(("127.0.0.1",0));port=s.getsockname()[1]
    config=workspace/"server.toml"
    config.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads=1\nmax_inflight=32\n[application]\nroot="app"\n[php]\nini="php.ini"\n')
    env=dict(os.environ,SAKER_EXPERIMENTAL_FIXED32="1",USE_ZEND_ALLOC="1")
    # Validate the actual production schema and path policy before starting
    # Zend, so fixture configuration failures are distinct from engine failures.
    subprocess.run([binary,"--check-config",str(config)],env=env,check=True,timeout=15)
    log=workspace/"server.log"
    with log.open("w+") as output:
        p=subprocess.Popen([binary,"--config",str(config)],stdout=output,stderr=subprocess.STDOUT,env=env)
        def wait_for(test,seconds=5):
            deadline=time.monotonic()+seconds
            while time.monotonic()<deadline:
                assert p.poll() is None,log.read_text()
                if test():return
                time.sleep(.005)
            raise AssertionError(log.read_text())
        def call(token,delay=0,expected=201):
            conn=http.client.HTTPConnection("127.0.0.1",port,timeout=8)
            try:
                auth=base64.b64encode(f"user{token}:pass{token}".encode()).decode()
                conn.request("POST",f"/api?token={token}&delay={delay}",f"value=b{token}",{
                    "Content-Type":"application/x-www-form-urlencoded","X-Probe":f"h{token}",
                    "Cookie":f"probe=c{token}","Authorization":"Basic "+auth})
                r=conn.getresponse();data=r.read()
                assert r.status==expected,(token,r.status,data)
                if expected==201:
                    assert r.headers.get_all("X-Isekai-Token")==[str(token)]
                    assert r.headers.get_all("Set-Cookie")==[f"probe=r{token}"]
                    assert data==f"start:{token}|end:{token}".encode(),(token,data)
            finally:conn.close()
        try:
            wait_for(lambda:"PHrunner listening on" in log.read_text(),30)
            call(1);call(2,10)
            # Existing static routing still goes through production dispatch.
            conn=http.client.HTTPConnection("127.0.0.1",port,timeout=3)
            conn.request("GET","/static.txt");r=conn.getresponse();assert r.status==200 and r.read()==b"static-ok";conn.close()
            # Saturation: all slots have suspended before submitting 33rd.
            with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
                jobs=[pool.submit(call,100+i,1800) for i in range(32)]
                wait_for(lambda:all((root/"signals"/f"{100+i}.ready").exists() for i in range(32)))
                call(999,0,503)
                for f in jobs:f.result()
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                for f in [pool.submit(call,1000+i,10+i%5) for i in range(96)]:f.result()
            # Real disconnect, PHP finally must run before the slot is reused.
            token=5000
            auth=base64.b64encode(b"user5000:pass5000").decode()
            body=b"value=b5000"
            with socket.create_connection(("127.0.0.1",port),timeout=3) as s:
                s.sendall((f"POST /api?token={token}&delay=1800 HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Probe: h{token}\r\nCookie: probe=c{token}\r\nAuthorization: Basic {auth}\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()+body)
                wait_for(lambda:(root/"signals/5000.ready").exists())
                s.shutdown(socket.SHUT_RDWR)
            wait_for(lambda:(root/"signals/5000.done").exists(),1)
            call(5001,5)
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                a=pool.submit(call,6001,500);b=pool.submit(call,6002,500)
                wait_for(lambda:all((root/"signals"/f"{i}.ready").exists() for i in [6001,6002]))
                p.send_signal(signal.SIGTERM)
                a.result();b.result()
            assert p.wait(timeout=15)==0,log.read_text()
            out=log.read_text();print(out,end="")
            assert "SAKER_FIXED32_MAIN_DRAINED admitted=134 completed=133 abandoned=1 peak=32" in out,out
            print("SAKER_FIXED32_MAIN_GATE_OK")
        finally:
            if p.poll() is None:p.kill();p.wait()
            if p.returncode!=0:print(log.read_text())
