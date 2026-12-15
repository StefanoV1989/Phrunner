#!/usr/bin/env python3
"""Actual Axum router admission, owner recycle, deadlines and disconnect."""
import concurrent.futures
import http.client
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import time

env=dict(os.environ, ISEKAI_HTTP_FIXTURE=str(Path(__file__).with_name("http-fixture.php").resolve()))
shutdown_signal=getattr(signal,sys.argv[2]) if len(sys.argv)>2 else signal.SIGINT
assert shutdown_signal in (signal.SIGINT,signal.SIGTERM)
p=subprocess.Popen([sys.argv[1]],stdout=subprocess.PIPE,text=True,env=env)
def status():
    c=http.client.HTTPConnection("127.0.0.1",port,timeout=3)
    try:
        c.request("GET","/stats")
        r=c.getresponse()
        assert r.status==200
        return tuple(map(int,r.read().split()))
    finally:c.close()
def wait_for(predicate,seconds=5):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        s=status()
        if predicate(s):return s
        time.sleep(.005)
    raise AssertionError(("stats timeout",status()))
def wire(token,cancel=0,delay=10):
    body=f"value=b{token}".encode()
    return (f"POST /isekai?token={token}&cancel={cancel} HTTP/1.1\r\n"
            f"Host: 127.0.0.1\r\nX-Probe: h{token}\r\nCookie: probe=c{token}\r\n"
            f"X-Isekai-Wait: {delay}\r\nContent-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()+body
def call(token,cancel=0,delay=10,expected=None):
    with socket.create_connection(("127.0.0.1",port),timeout=6) as c:
        c.sendall(wire(token,cancel,delay))
        r=http.client.HTTPResponse(c);r.begin()
        assert r.status==(expected if expected is not None else (409 if cancel else 201)),(token,r.status)
        body=r.read()
        if expected is None:
            assert r.headers.get_all("X-Isekai-Token")==[str(token)]
            assert r.headers.get_all("Set-Cookie")==[f"probe=r{token}"]
            assert body==(f"cancel:{token}" if cancel else f"start:{token}|end:{token}").encode()
        return r.status
try:
    assert select.select([p.stdout],[],[],30)[0],"router startup timeout"
    line=p.stdout.readline().strip();assert line.startswith("ISEKAI_ROUTER_READY "),line
    port=int(line.split()[1])
    # Partial batches must complete; no waiting for width=32.
    call(1)
    call(2,1)
    # A single slot is freed while siblings remain active, and new work
    # may enter without waiting for the entire wave.
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
        jobs=[pool.submit(call,100+i,0,1200) for i in range(32)]
        wait_for(lambda s:s[0]==32)
        call(999,expected=503)
        for f in jobs:f.result()
    assert wait_for(lambda s:s[0]==0)[1]==32
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        jobs=[pool.submit(call,1000+i,int(i%7==0),10+(i%5)*15) for i in range(192)]
        for f in jobs:f.result()
    # Actual peer close while native Fiber is suspended.
    before=wait_for(lambda s:s[0]==0)
    with socket.create_connection(("127.0.0.1",port),timeout=3) as c:
        c.sendall(wire(5000,0,1800))
        wait_for(lambda s:s[0]==1)
        c.shutdown(socket.SHUT_RDWR)
    after=wait_for(lambda s:s[0]==0 and s[4]==before[4]+1,3)
    assert after[3]==before[3],(before,after)
    call(5001)
    # A malformed fixture must never reach C; general router parsing is
    # handled by Hyper/Axum, not the old fixed wire parser.
    before=wait_for(lambda s:s[0]==0)
    with socket.create_connection(("127.0.0.1",port),timeout=3) as c:
        c.sendall(wire(6000).replace(b"X-Probe: h6000",b"X-Probe: wrong"))
        r=http.client.HTTPResponse(c);r.begin();assert r.status==400;r.read()
    assert status()[2]==before[2]
    final=status()
    assert final[0]==0 and final[1]==32 and final[2]==final[3]+final[4] and final[4]>=1 and final[5]>=1,final
    # Verify actual graceful shutdown while both a normal request and
    # a deadline/cancel request still own suspended Zend contexts.
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        normal=pool.submit(call,7001,0,1200)
        deadline=pool.submit(call,7002,1,1200)
        live=wait_for(lambda s:s[0]==2)
        assert live[2]==final[2]+2,live
        p.send_signal(shutdown_signal)
        assert normal.result()==201
        assert deadline.result()==409
    out,_=p.communicate(timeout=15);print(out,end="")
    expected=f"ISEKAI_ROUTER_OWNER_DRAINED admitted={final[2]+2} completed={final[3]+2} abandoned={final[4]}"
    assert p.returncode==0 and expected in out,(p.returncode,out,expected)
    assert f"ISEKAI_ROUTER_STOP signal={int(shutdown_signal)}" in out,out
    print("ISEKAI_AXUM_ROUTER_GATE_OK",shutdown_signal.name,"active peak admitted completed abandoned rejected:",*final)
finally:
    if p.poll() is None:p.kill();p.wait()
