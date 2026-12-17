#!/usr/bin/env python3
"""Exercise the real snapshot gateway, without loading a framework or benchmarking."""
from contextlib import contextmanager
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

gateway = str(Path(sys.argv[1]).resolve())
release = str(Path(sys.argv[3]).resolve()) if len(sys.argv)==4 else None
out = Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=True)

def request(port, method, path, payload=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1",port,timeout=10)
    try:
        connection.request(method,path,payload,headers or {})
        reply=connection.getresponse()
        return reply.status,reply.read()
    finally:
        connection.close()


def stop(proc, signum=signal.SIGTERM):
    if proc.poll() is None:
        proc.send_signal(signum)
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise


@contextmanager
def start_release(binary, root, ini, public_port, worker_port):
    site=root/"site"
    public=site/"public"
    public.mkdir(parents=True)
    classic=r"""<?php
if($_SERVER['REQUEST_METHOD']==='POST'){
    file_put_contents(dirname(__DIR__,2).'/classic.log',file_get_contents('php://input')."\n",FILE_APPEND|LOCK_EX);
}
header('Content-Type: text/plain');
echo 'classic';
"""
    (public/"classic.php").write_text(classic)
    index=public/"index.php"
    index.write_text(r"""<?php
$boot=phrunner_run_once(static fn()=>true);
phrunner_on_request(static function() use($boot){
    if (!$boot) throw new LogicException('boot not observed');
    file_put_contents(dirname(__DIR__,2).'/classic.log',file_get_contents('php://input')."\n",FILE_APPEND|LOCK_EX);
    header('Content-Type: text/plain');
    echo 'classic-discovery';
},true);
""")
    cfg=root/"gateway.toml"
    cfg.write_text(
        f'[server]\nlisten="127.0.0.1:{public_port}"\nphp_threads=1\nmax_inflight=8\n'
        f'[application]\nroot={json.dumps(str(site))}\n'
        f'[php]\nini={json.dumps(str(ini))}\npersistent_auto=true\nentrypoints=["/index.php","/classic.php"]\n'
        f'[proxy]\nmax_inflight=4\nconnect_timeout_ms=800\ntimeout_ms=2500\npool_idle_per_route=0\n'
        f'[[proxy.routes]]\nprefix="/probe/"\naddress="127.0.0.1:{worker_port}"\nhost="fixture.test"\n'
    )
    log_path=out/"release-gateway.log"
    with log_path.open("wb") as log:
        proc=subprocess.Popen([binary,"--config",str(cfg)],stdout=log,stderr=subprocess.STDOUT,
                              env=dict(os.environ,TENSEKAI_CI_SNAPSHOT_BRIDGE="1"))
        try:
            for _ in range(180):
                assert proc.poll() is None, log_path.read_text()
                try:
                    assert request(public_port,"GET","/classic.php")== (200,b"classic")
                    break
                except ConnectionRefusedError:
                    time.sleep(.05)
            else:
                raise AssertionError("release gateway not ready")
            yield root/"classic.log",index,log_path
        finally:
            stop(proc,signal.SIGINT)
        assert proc.returncode==0, log_path.read_text()


with tempfile.TemporaryDirectory(prefix="tensei-verified-fixture-") as temp:
    root = Path(temp)
    bootstrap = root / "bootstrap.php"
    bootstrap.write_text(r"""<?php
file_put_contents(__DIR__.'/bootstrap.log', "boot\n", FILE_APPEND);
function tensei_http_dispatch(string $method, string $uri, string $body, array $headers): array {
    static $count = 0;
    ++$count;
    file_put_contents(__DIR__.'/effects.log', $body."\n", FILE_APPEND | LOCK_EX);
    return [200, [['Content-Type','application/json']], json_encode([$method,$body,$count],JSON_THROW_ON_ERROR)];
}
""")
    ini = root / "fixture.ini"
    ini.write_text("opcache.enable=0\nopcache.enable_cli=0\nsession.auto_start=0\ndisplay_errors=0\nlog_errors=1\n")
    env = dict(os.environ, PHP_INI_SCAN_DIR="", USE_ZEND_ALLOC="1",
               TENSEI_BOOTSTRAP=str(bootstrap), TENSEI_REQUIRE_VERIFIED_FIXTURE="1",
               TENSEI_PHASE_TELEMETRY="0")
    worker_libs = os.environ.get("TENSEI_FIXTURE_LIBDIR")
    if worker_libs:
        # The experimental SDK is linked on a different runner ABI from
        # the stock Ubuntu 24.04 release gate. Never set this globally:
        # the release subprocess below must use the distribution ABI.
        libdir = Path(worker_libs).resolve(strict=True)
        assert (libdir/"libpq.so.5").is_file()
        env["LD_LIBRARY_PATH"] = str(libdir)
        env["LD_BIND_NOW"] = "1"
    for name in ("TENSEI_TRACKED_EPOCH", "TENSEI_Z2_PRIME", "TENSEI_DETAIL"):
        env.pop(name, None)

    def port():
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            return listener.getsockname()[1]

    for mode in ("warm-diagnostic", "disposable", "tracked"):
        # Legacy/no-reset, fresh and unverified tracked state must not even
        # execute the fixture bootstrap in this strict run.
        with (out / f"refused-{mode}.log").open("wb") as log:
            args = [gateway, str(port()), str(ini), "1"]
            deny = subprocess.run(args, env=dict(env,TENSEI_RESET_MODE=mode), stdout=log, stderr=subprocess.STDOUT, timeout=20)
        assert deny.returncode != 0
        rejection=(out / f"refused-{mode}.log").read_text()
        assert "verified fixture requires tracked-verified epoch" in rejection, rejection
        assert not (root/"bootstrap.log").exists()

    listen = port()
    positive_log = out / "admitted.log"
    with positive_log.open("wb") as log:
        proc = subprocess.Popen([gateway,str(listen),str(ini),"1"],
                                env=dict(env, TENSEI_RESET_MODE="tracked-verified",TENSEI_TRACKED_EPOCH="1"),
                                stdout=log, stderr=subprocess.STDOUT)
        effects = ["first", "second", "third"]
        try:
            for _ in range(200):
                assert proc.poll() is None, positive_log.read_text()
                if "TENSEI_HTTP_READY" in positive_log.read_text():
                    break
                time.sleep(.05)
            else:
                raise AssertionError(f"Gateway not ready: {positive_log.read_text()}")
            for method, path in (("POST","/probe/other"), ("POST","/__sandbox/unregistered"),
                                 ("POST","/probe/?other=1"), ("GET","/probe/")):
                conn = http.client.HTTPConnection("127.0.0.1",listen,timeout=10)
                try:
                    conn.request(method,path,"not-admitted",{"X-Runtime-Mode":"isekai"})
                    reply=conn.getresponse()
                    assert (reply.status,reply.read()) == (404,b"unqualified fixture route")
                finally:
                    conn.close()
            assert not (root/"effects.log").exists(), "nonmatching request reached snapshot handler"
            for token in effects:
                status,body=request(listen,"POST","/probe/",token)
                assert status==200 and json.loads(body)==["POST",token,1], (status,body)
            if release:
                release_port=port()
                with start_release(release,root,ini,release_port,listen) as (classic_log,index,release_log):
                    assert request(release_port,"POST","/probe/","first-classic",
                                   {"X-Runtime-Mode":"isekai"}) == (200,b"classic-discovery")
                    for token in ("via-gateway-1","via-gateway-2"):
                        status,body=request(release_port,"POST","/probe/",token)
                        assert status==200 and json.loads(body)==["POST",token,1], (status,body)
                        effects.append(token)
                        assert request(release_port,"POST","/classic.php",token)==(200,b"classic")
                    status,_=request(release_port,"POST","/probe/wrong","unadmitted",
                                     {"X-Runtime-Mode":"isekai"})
                    assert status==404
                    stop(proc)
                    status,_=request(release_port,"POST","/probe/","worker-stopped")
                    assert status==502, status
                    assert classic_log.read_text().splitlines()==["first-classic","via-gateway-1","via-gateway-2"]
                    with index.open("a") as file:
                        file.write("\n// new fixture generation\n")
                    for _ in range(200):
                        if "SAKER_PERSISTENT_GENERATION epoch=2" in release_log.read_text():
                            break
                        time.sleep(.05)
                    else:
                        raise AssertionError("deployment observer did not invalidate the fixture generation")
                    assert request(release_port,"POST","/probe/","new-generation") == (200,b"classic-discovery")
                    assert classic_log.read_text().splitlines()==[
                        "first-classic","via-gateway-1","via-gateway-2","new-generation"
                    ]
        finally:
            stop(proc)
        assert proc.returncode==0, positive_log.read_text()
    text=positive_log.read_text()
    assert "TENSEI_VERIFIED_FIXTURE_READY owner=0" in text
    assert "TENSEI_EPOCH_SELFTEST_OK" in text and "TENSEI_HTTP_DRAINED owners=1" in text
    assert (root/"bootstrap.log").read_text().splitlines()==["boot"]
    assert (root/"effects.log").read_text().splitlines()==effects
print("TENSEI_VERIFIED_FIXTURE_OK: sealed baseline used, state restored, one effect per POST")

if release:
    print("TENSEKAI_RELEASE_BRIDGE_OK: first POST Classic, qualified POSTs snapshot, stale deployment Classic, no replay on worker loss")
