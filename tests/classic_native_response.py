#!/usr/bin/env python3
"""Classic real HTTP lifetime/ownership gate; no timing assertions or ISEKAI."""
import concurrent.futures
import hashlib
import http.client
import pathlib
import signal
import socket
import subprocess
import sys
import tempfile
import time

binary = pathlib.Path(sys.argv[1]).resolve(strict=True)
log = pathlib.Path(sys.argv[2]).resolve()
log.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(prefix="tensekai-classic-response-") as temp:
    root = pathlib.Path(temp)
    public = root / "app/public"
    public.mkdir(parents=True)
    (public / "index.php").write_text(r"""<?php
static $calls = 0;
$token = $_GET['id'] ?? 'ready';
if (++$calls !== 1 || !preg_match('/^[a-z0-9]+$/D', $token)) {
    http_response_code(500); exit;
}
header('Content-Type: application/octet-stream');
header('X-Identity: ' . $token);
header('X-Repeat: a', false);
header('X-Repeat: b', false);
if (isset($_GET['overflow'])) {
    for ($i=0; $i<180; ++$i) header('X-Large-'.$i.': '.str_repeat('z',512));
    echo 'not a valid response'; return;
}
if (isset($_GET['empty'])) {http_response_code(204); return;}
if (isset($_GET['error'])) {http_response_code(418); echo $token; return;}
if (isset($_GET['input'])) {
    if (($_SERVER['HTTP_X_MARSHAL_TEST'] ?? '') !== $token ||
        ($_COOKIE['identity'] ?? '') !== $token ||
        file_get_contents('php://input') !== $token) {
        http_response_code(500); return;
    }
}
$n = (int)($_GET['n'] ?? 1);
if ($n<0 || $n>16777216) {http_response_code(400); return;}
$pattern = hash('sha256', $token, true);
echo substr(str_repeat($pattern, (int)ceil($n/32)), 0, $n);
""")
    (root / "app/Madosho").write_text("isekai=false\n")
    (root / "php.ini").write_text("[PHP]\ndisplay_errors=Off\nlog_errors=On\nmemory_limit=128M\noutput_buffering=0\nvariables_order=EGPCS\n[opcache]\nopcache.enable=1\nopcache.enable_cli=1\n")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    config = root / "server.toml"
    config.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads=4\nmax_inflight=32\n[application]\nroot="app"\npublic="public"\n[php]\nentrypoints=["/index.php"]\nini="php.ini"\n')
    def request(token, n=1, mode="", method="GET"):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        try:
            conn.request(method, f"/index.php?id={token}&n={n}{mode}",
                         token if method == "POST" else None,
                         {"X-Marshal-Test":token,"Cookie":"identity="+token})
            response=conn.getresponse()
            data=response.read()
            expected=204 if "empty" in mode else 500 if "overflow" in mode else 418 if "error" in mode else 200
            assert response.status==expected,(token,response.status,data[:128])
            if expected==500:
                assert b"not a valid response" not in data
                return
            assert response.getheader("X-Identity")==token
            assert [v for k,v in response.getheaders() if k.lower()=="x-repeat"]==["a","b"]
            if method=="HEAD" or expected==204:
                assert data==b""
            elif expected==418:
                assert data==token.encode()
            else:
                pattern=hashlib.sha256(token.encode()).digest()
                assert data==(pattern*((n+31)//32))[:n], (token,n,len(data))
        finally:
            conn.close()
    with log.open("wb") as output:
        proc=subprocess.Popen([str(binary),"--config",str(config)],cwd=root,stdout=output,stderr=subprocess.STDOUT)
        try:
            for _ in range(200):
                assert proc.poll() is None,proc.returncode
                try:
                    request("ready")
                    break
                except OSError:
                    time.sleep(.05)
            else:
                raise AssertionError("server not ready")
            # Hold large native response buffers while later requests mutate
            # worker state. Abort one client and check future replies as well.
            slow=http.client.HTTPConnection("127.0.0.1",port,timeout=30)
            slow.request("GET","/index.php?id=slow&n=8388608")
            response=slow.getresponse()
            assert response.status==200
            assert response.read(32)==hashlib.sha256(b"slow").digest()
            sizes=(0,1,255,4095,4096,4097,65536,1048576)
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(lambda i:request(f"req{i}",sizes[i%len(sizes)],"&input=1","POST"),range(128)))
            assert response.read()==hashlib.sha256(b"slow").digest()*(8388608//32-1)
            slow.close()
            aborted=http.client.HTTPConnection("127.0.0.1",port,timeout=30)
            aborted.request("GET","/index.php?id=abort&n=8388608")
            assert aborted.getresponse().status==200
            aborted.close()
            request("limit",16777216)
            request("head",8192,method="HEAD")
            request("empty",0,"&empty=1")
            request("error",0,"&error=1")
            request("overflow",0,"&overflow=1")
            request("after",4097)
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            try: proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait();raise
            assert proc.returncode==0,proc.returncode
assert "TENSEKAI_CORE_DEFAULT_ACTIVE" not in log.read_text(errors="replace")
print("TENSEKAI_CLASSIC_NATIVE_RESPONSE_OK",flush=True)
