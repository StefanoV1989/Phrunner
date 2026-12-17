#!/usr/bin/env python3
"""Exercise the real snapshot gateway and a matched synthetic admission screen."""
from contextlib import contextmanager, ExitStack
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import signal
import statistics
import struct
import re
import runpy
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


ENTRYPOINT_SOURCE=r"""<?php
\Tensekai\Runtime::run(static function(){ return true; }, static function($app,$method,$uri,$body,$headers){
    if (!$app) throw new LogicException('boot not observed');
    file_put_contents(dirname(__DIR__,2).'/classic.log',$body."\n",FILE_APPEND|LOCK_EX);
    return [200,[['Content-Type','text/plain']],'classic-discovery'];
});
"""


@contextmanager
def start_release(binary, root, ini, public_port, worker_port, receipt, scope, private_socket, *, mismatched=False, lock_control=False):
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
    index.write_text(ENTRYPOINT_SOURCE + ("\n// different code identity\n" if mismatched else ""))
    runtime=(Path(__file__).resolve().parents[2]/"adapters/runtime/src/Runtime.php").resolve()
    mode=site/"Madosho"
    mode.write_text("mode=isekai\n")
    php=(Path(__file__).resolve().parents[2]/".build/php/bin/php").resolve()
    ini=root/"release.ini"
    ini.write_text(f'opcache.enable=0\nopcache.enable_cli=0\nauto_prepend_file="{runtime}"\n')
    cfg=root/"gateway.toml"
    cfg.write_text(
        f'[server]\nlisten="127.0.0.1:{public_port}"\nphp_threads=1\nmax_inflight=8\n'
        f'[application]\nroot={json.dumps(str(site))}\n'
        f'[php]\nini={json.dumps(str(ini))}\npersistent_auto=true\nentrypoints=["/index.php","/classic.php"]\n'
        f'[proxy]\nmax_inflight=128\nconnect_timeout_ms=800\ntimeout_ms=2500\npool_idle_per_route=0\n'
        f'[[proxy.routes]]\nprefix="/probe/"\naddress="127.0.0.1:{worker_port}"\nhost="fixture.test"\n'
    )
    log_path=out/("release-mismatch.log" if mismatched else "release-lock-control.log" if lock_control else "release-gateway.log")
    with log_path.open("wb") as log:
        launch=dict(os.environ,TENSEKAI_CI_SNAPSHOT_BRIDGE="1",
                    TENSEKAI_CI_SNAPSHOT_READY_FD=str(receipt.fileno()),
                    TENSEKAI_CI_SNAPSHOT_SCOPE=scope,TENSEKAI_CI_SNAPSHOT_SOCKET=str(private_socket),
                    TENSEKAI_EXPERIMENTAL_INSPECTOR_PHP=str(php))
        launch.pop("TENSEKAI_CI_ADMISSION_LOCK_CONTROL",None)
        if lock_control:
            launch["TENSEKAI_CI_ADMISSION_LOCK_CONTROL"]="1"
        proc=subprocess.Popen([binary,"--config",str(cfg)],stdout=log,stderr=subprocess.STDOUT,
                              pass_fds=(receipt.fileno(),),env=launch)
        receipt.close()
        try:
            for _ in range(180):
                assert proc.poll() is None, log_path.read_text()
                if "TENSEKAI_ADMISSION_SHADOW epoch=1 candidates=1" in log_path.read_text():
                    try:
                        with socket.create_connection(("127.0.0.1",public_port),timeout=.1):
                            break
                    except OSError:
                        pass
                time.sleep(.05)
            else:
                raise AssertionError("release gateway not ready")
            yield root/"classic.log",mode,log_path,proc.pid
        finally:
            stop(proc,signal.SIGINT)
        assert proc.returncode==0, log_path.read_text()


def memory(pid):
    page=Path(f"/proc/{pid}/smaps_rollup").read_text()
    return {
        name.lower()+"_kib":int(re.search(rf"^{name}:\s+(\d+) kB$",page,re.M)[1])
        for name in ("Rss","Pss")
    }


def admission_screen(worker_pid, arms):
    # Identical real snapshot, request body, reset cadence, Unix transport
    # and authenticated worker. The only difference is the admission read.
    lua=out/"admission-screen.lua"
    lua.write_text(r"""
wrk.method="POST"
wrk.body="admission-bench"
wrk.headers["Content-Type"]="text/plain"
done=function(s,l,r)
    local e=s.errors
    io.write(string.format(
        "ADMISSION_SAMPLE %.5f %.3f %.3f %d %d\n",
        s.requests*1000000/s.duration,l:percentile(95)/1000,l:percentile(99)/1000,
        s.requests,e.connect+e.read+e.write+e.status+e.timeout))
end
""")
    rows=[]
    for round_no,order in enumerate((("lock","atomic"),("atomic","lock"),("lock","atomic"),("atomic","lock")),1):
        for arm in order:
            port,pid=arms[arm]
            path=f"http://127.0.0.1:{port}/probe/"
            cmd=["wrk","-t","2","-c","64","--timeout","3s","-s",lua]
            assert request(port,"POST","/probe/","admission-bench")== (200,b'["POST","admission-bench",1]')
            subprocess.run([*cmd,"-d","2s",path],check=True,capture_output=True,timeout=12)
            proc=subprocess.Popen([*cmd,"-d","4s",path],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
            try:
                time.sleep(2)
                resources={"gateway":memory(pid),"same_worker":memory(worker_pid)}
                output,_=proc.communicate(timeout=15)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            (out/f"admission-{round_no}-{arm}.log").write_text(output)
            assert proc.returncode==0,output
            sample=re.search(r"ADMISSION_SAMPLE (\S+) (\S+) (\S+) (\d+) (\d+)",output)
            assert sample,output
            rps,p95,p99=map(float,sample.groups()[:3])
            done,errors=map(int,sample.groups()[3:])
            assert done>0 and errors==0,output
            rows.append(dict(round=round_no,arm=arm,concurrency=64,rps=rps,p95_ms=p95,p99_ms=p99,
                             responses=done,errors=errors,**resources))
    metrics=("rps","p95_ms","p99_ms")
    medians={arm:{
        **{k:statistics.median(row[k] for row in rows if row["arm"]==arm) for k in metrics},
        **{f"{which}_{k}":statistics.median(row[which][k] for row in rows if row["arm"]==arm)
           for which in ("gateway","same_worker") for k in ("rss_kib","pss_kib")},
    } for arm in arms}
    (out/"admission-screen.json").write_text(json.dumps({"scope":"synthetic, same sealed worker and authenticated Unix transport",
        "rows":rows,"median":medians},indent=2)+"\n")
    print("TENSEKAI_ADMISSION_AB "+json.dumps(medians,separators=(",",":")))


def read_owner_receipt(listener, worker, *, rejected_peers):
    deadline = time.monotonic() + 30
    credential = struct.Struct("3i")
    while True:
        left = deadline - time.monotonic()
        assert left > 0, "native owner receipt timed out"
        listener.settimeout(left)
        peer, _ = listener.accept()
        with peer:
            observed = peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, credential.size)
            if credential.unpack(observed) != (worker.pid, os.geteuid(), os.getegid()):
                rejected_peers.append("not-owner")
                continue
            assert worker.poll() is None, "native owner exited before receipt"
            peer.settimeout(left)
            with peer.makefile("rb") as stream:
                return stream.read(87)


def exercise_literal_seed(root, ini, env, port):
    """Use parser-generated data, not tenant PHP, to seed a strict owner."""
    php = (Path(__file__).resolve().parents[2]/".build/php/bin/php").resolve()
    parser = Path(__file__).resolve().parents[2]/"adapters/runtime/tools/inspect-entrypoint.php"
    forbidden = root / "unexpected-literal-execution"
    sentinel = root / "must-not-bootstrap.php"
    sentinel.write_text(f"<?php file_put_contents({json.dumps(str(forbidden))},'ran');")
    source = r"""<?php \Tensekai\Runtime::run(static function(){return ['neutral', 7, [true, null]];}, static function(){throw new \LogicException('not loaded');});"""
    result = subprocess.run([php,"-n",parser,"--neutral-plan"],input=source.encode(),
                            capture_output=True,check=True,timeout=5)
    plan = result.stdout
    expected = ["neutral",7,[True,None]]
    assert json.loads(plan) == {"schema":1,"shape":"combined-candidate","state":expected}
    mode_env = dict(env,TENSEI_RESET_MODE="tracked-verified",TENSEI_TRACKED_EPOCH="1",
                    TENSEI_BOOTSTRAP=str(sentinel))
    scope = os.urandom(32)
    code = hashlib.sha256(source.encode()).digest()

    def frame(payload, *, scope_id=scope, code_id=code):
        raw = b"TNSPLAN1" + scope_id + code_id + len(payload).to_bytes(2, "big") + payload
        return raw + hashlib.sha256(raw).digest()

    valid = frame(plan)
    repo=Path(__file__).resolve().parents[2]
    satellite=runpy.run_path(str(repo/"tests/managed_scope_satellite.py"))["exercise"]
    actual, actual_scope, actual_source = satellite(
        release,Path("/opt/tensekai-ci/php-cli"),out/"satellite",port())
    # These are synthetic test inputs. Identities come from the fixture's
    # independent launch/source expectations, not the received wire header.
    (out/"supervisor-native-offer.bin").write_bytes(actual)
    (out/"supervisor-native-expected.bin").write_bytes(actual_scope+actual_source)
    replacement, next_scope, next_source = satellite(
        release,Path("/opt/tensekai-ci/php-cli"),out/"satellite-replacement",port(),replacement=True)
    assert actual_scope!=next_scope and actual_source!=next_source
    (out/"supervisor-next-offer.bin").write_bytes(replacement)
    (out/"supervisor-next-expected.bin").write_bytes(next_scope+next_source)


    obj = json.dumps({"schema":1,"shape":"combined-candidate","state":{"0":"not a list"}}).encode()
    for label,wire,seal,failure in (
        ("unsealed",valid,False,"literal plan must be sealed and bounded"),
        ("object",frame(obj),True,"unsupported neutral plan value"),
        ("wrong-scope",frame(plan,scope_id=os.urandom(32)),True,"wrong managed literal scope or source"),
        ("wrong-source",frame(plan,code_id=os.urandom(32)),True,"wrong managed literal scope or source"),
        ("modified",valid[:-1]+bytes([valid[-1]^1]),True,"invalid managed literal checksum"),
        ("valid",valid,True,None),
        ("satellite",actual,True,None),
    ):
        descriptor=os.memfd_create("neutral-fixture",os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
        receipt, notify = socket.socketpair()
        log_path=out/f"literal-seed-{label}.log"
        with ExitStack() as stack, receipt, notify, os.fdopen(descriptor,"w+b") as handle, log_path.open("wb") as log:
            handle.write(wire)
            handle.flush()
            if seal:
                fcntl.fcntl(descriptor,fcntl.F_ADD_SEALS,fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL)
            scope_for_run, code_for_run, state_for_run=(actual_scope,actual_source,["ready",1]) \
                if label=="satellite" else (scope,code,expected)
            launch=dict(mode_env,TENSEI_CI_NEUTRAL_PLAN_FD=str(descriptor),TENSEI_CI_MANAGED_PLAN_FRAME="1",
                        TENSEI_FIXTURE_READY_FDS=str(notify.fileno()),TENSEI_FIXTURE_SCOPE=scope_for_run.hex(),
                        TENSEI_FIXTURE_CODE=code_for_run.hex())
            listen=port()
            named = None
            peers = []
            notify_fds = (notify.fileno(),)
            if label == "satellite":
                private = root/"owner-ready"
                private.mkdir(mode=0o700)
                endpoint = private/"ready.sock"
                named = stack.enter_context(socket.socket(socket.AF_UNIX,socket.SOCK_STREAM))
                named.bind(str(endpoint))
                named.listen(4)
                # An unrelated local process connects without providing a receipt.
                # Its connection must be rejected based on kernel credentials.
                with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as unrelated:
                    unrelated.connect(str(endpoint))
                launch.pop("TENSEI_FIXTURE_READY_FDS")
                launch["TENSEI_FIXTURE_READY_SOCKET"] = str(endpoint)
                notify_fds = ()
            worker=subprocess.Popen([gateway,str(listen),str(ini),"1"],env=launch,
                                    pass_fds=(descriptor,*notify_fds),stdout=log,stderr=subprocess.STDOUT)
            notify.close()
            try:
                if named is not None:
                    reported=read_owner_receipt(named,worker,rejected_peers=peers)
                    assert peers == ["not-owner"], peers
                else:
                    receipt.settimeout(30)
                    with receipt.makefile("rb") as read:
                        reported=read.read(87)
                if failure:
                    assert worker.wait(timeout=20)!=0 and not reported,log_path.read_text()
                    log_text=log_path.read_text()
                    assert failure in log_text and "TENSEI_HTTP_READY" not in log_text,log_text
                    assert not forbidden.exists()
                    continue
                expected_receipt=(b"TNSEAL02"+listen.to_bytes(2,"big")+(1).to_bytes(8,"big")+
                                  scope_for_run+code_for_run+worker.pid.to_bytes(4,"big"))
                assert reported==expected_receipt,log_path.read_text()
                assert worker.poll() is None and "TENSEI_VERIFIED_FIXTURE_READY owner=0" in log_path.read_text()
                for payload in ("seed-a","seed-b","seed-c"):
                    status,body=request(listen,"POST","/probe/",payload)
                    assert status==200 and json.loads(body)==[payload,1,state_for_run],(status,body)
                assert not forbidden.exists()
            finally:
                stop(worker)
            assert worker.returncode==0 and "TENSEI_LITERAL_STATE_SEEDED owner=0" in log_path.read_text()
    print("TENSEKAI_NATIVE_OWNER_KERNEL_PEER_READY_OK")
    print("TENSEKAI_REAL_SATELLITE_TO_NATIVE_OWNER_FIXTURE_OK")
    print("TENSEKAI_MANAGED_FRAME_NATIVE_OWNER_READY_OK")
    print("TENSEKAI_LITERAL_OWNER_SEED_RESTORED_OK")


with tempfile.TemporaryDirectory(prefix="tensei-verified-fixture-") as temp:
    root = Path(temp)
    bootstrap = root / "bootstrap.php"
    bootstrap.write_text(r"""<?php
file_put_contents(__DIR__.'/bootstrap.log', "boot\n", FILE_APPEND);
function tensei_http_dispatch(string $method, string $uri, string $body, array $headers): array {
    static $count = 0;
    ++$count;
    if ($body!=='admission-bench') file_put_contents(__DIR__.'/effects.log', $body."\n", FILE_APPEND | LOCK_EX);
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
    scope_hash=hashlib.sha256(os.urandom(32))
    for bound in (ENTRYPOINT_SOURCE.encode(),bootstrap.read_bytes(),ini.read_bytes(),Path(gateway).read_bytes()):
        scope_hash.update(len(bound).to_bytes(8,"big"))
        scope_hash.update(bound)
    scope=scope_hash.hexdigest()
    worker_sockets=[]
    release_sockets=[]
    if release:
        for _ in range(3):
            worker_side,release_side=socket.socketpair()
            worker_sockets.append(worker_side)
            release_sockets.append(release_side)
    fds=tuple(s.fileno() for s in worker_sockets)
    launch=dict(env,TENSEI_RESET_MODE="tracked-verified",TENSEI_TRACKED_EPOCH="1")
    if fds:
        control=root/"private"
        control.mkdir(mode=0o700)
        private_socket=control/"snapshot.sock"
        launch.update(TENSEI_FIXTURE_READY_FDS=",".join(map(str,fds)),TENSEI_FIXTURE_SCOPE=scope,
                      TENSEI_FIXTURE_CODE=hashlib.sha256(ENTRYPOINT_SOURCE.encode()).hexdigest(),
                      TENSEI_FIXTURE_DATA_SOCKET=str(private_socket))
    with positive_log.open("wb") as log:
        proc = subprocess.Popen([gateway,str(listen),str(ini),"1"], env=launch,pass_fds=fds,
                                stdout=log, stderr=subprocess.STDOUT)
        for side in worker_sockets:
            side.close()
        effects = ["first", "second", "third"]
        try:
            for _ in range(200):
                assert proc.poll() is None, positive_log.read_text()
                ready=positive_log.read_text()
                if "TENSEI_HTTP_READY" in ready and "TENSEI_VERIFIED_FIXTURE_READY owner=0" in ready:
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
                # An exact registration shape without matching readiness is
                # still Classic, even if an HTTP client claims otherwise.
                mismatch_root=root/"mismatched"
                mismatch_root.mkdir()
                reject_port=port()
                with start_release(release,mismatch_root,ini,reject_port,listen,release_sockets[0],scope,private_socket,mismatched=True) as (classic_log,_,_,_):
                    assert request(reject_port,"POST","/probe/","digest-mismatch",
                                   {"X-Runtime-Mode":"isekai"}) == (200,b"classic-discovery")
                    assert classic_log.read_text().splitlines()==["digest-mismatch"]
                release_port=port()
                with ExitStack() as stack:
                    classic_log,mode,release_log,gateway_pid=stack.enter_context(start_release(
                        release,root,ini,release_port,listen,release_sockets[1],scope,private_socket))
                    control_root=root/"benchmark-control"
                    control_root.mkdir()
                    control_port=port()
                    control_log,_,_,control_pid=stack.enter_context(start_release(
                        release,control_root,ini,control_port,listen,release_sockets[2],scope,private_socket,lock_control=True))
                    for token in ("first-live", "via-gateway-1","via-gateway-2"):
                        status,body=request(release_port,"POST","/probe/",token)
                        assert status==200 and json.loads(body)==["POST",token,1], (status,body)
                        effects.append(token)
                    assert not classic_log.exists(), "discovery ran the Classic handler"
                    assert request(release_port,"POST","/classic.php","unrelated-classic")== (200,b"classic")
                    status,_=request(release_port,"POST","/probe/wrong","unadmitted",
                                     {"X-Runtime-Mode":"isekai"})
                    assert status==404
                    admission_screen(proc.pid,{"lock":(control_port,control_pid),"atomic":(release_port,gateway_pid)})
                    assert not control_log.exists(),"control took Classic path during screen"
                    stop(proc)
                    private_socket.unlink()
                    # Real replacement process binds both old addresses.
                    # The gateway must not send any HTTP bytes to either.
                    imposter_ready=root/"imposter-ready"
                    imposter_reads=root/"imposter-reads"
                    with (out/"imposter.log").open("wb") as imposter_log:
                        imposter=subprocess.Popen([sys.executable,"-u","-c",r"""
import pathlib, select, socket, sys
tcp=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
tcp.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
tcp.bind(('127.0.0.1',int(sys.argv[1])))
unix=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
unix.bind(sys.argv[2])
for listener in (tcp,unix): listener.listen(5)
pathlib.Path(sys.argv[3]).touch()
while True:
    ready,_,_=select.select([tcp,unix],[],[])
    for listener in ready:
        connection,_=listener.accept()
        with connection:
            connection.settimeout(1)
            try:
                data=connection.recv(65536)
                if data:
                    with pathlib.Path(sys.argv[4]).open('ab') as file: file.write(data)
                    connection.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 8\r\nConnection: close\r\n\r\nimposter')
            except OSError:
                pass
""",str(listen),str(private_socket),str(imposter_ready),str(imposter_reads)],stdout=imposter_log,stderr=subprocess.STDOUT)
                        try:
                            for _ in range(120):
                                assert imposter.poll() is None,(out/"imposter.log").read_text()
                                if imposter_ready.exists():
                                    break
                                time.sleep(.025)
                            else:
                                raise AssertionError("replacement did not bind both addresses")
                            status,body=request(release_port,"POST","/probe/","worker-stopped")
                            assert status==502,(status,body)
                            assert not imposter_reads.exists(),"request leaked to replacement"
                        finally:
                            stop(imposter)
                    assert classic_log.read_text().splitlines()==["unrelated-classic"]
                    print("TENSEKAI_SNAPSHOT_REPLACEMENT_REFUSED_OK")
                    mode.unlink()
                    for _ in range(200):
                        log=release_log.read_text()
                        if "SAKER_PERSISTENT_GENERATION epoch=2" in log and "candidates=0" in log:
                            break
                        time.sleep(.05)
                    else:
                        raise AssertionError("Madosho removal did not invalidate the fixture generation")
                    assert request(release_port,"POST","/probe/","new-generation") == (200,b"classic-discovery")
                    assert classic_log.read_text().splitlines()==["unrelated-classic","new-generation"]
                    print("TENSEKAI_OBSERVER_FIRST_LIVE_ISEKAI_OK")
        finally:
            for side in release_sockets:
                side.close()
            stop(proc)
        assert proc.returncode==0, positive_log.read_text()
    text=positive_log.read_text()
    assert "TENSEI_VERIFIED_FIXTURE_READY owner=0" in text
    assert "TENSEI_EPOCH_SELFTEST_OK" in text and "TENSEI_HTTP_DRAINED owners=1" in text
    assert (root/"bootstrap.log").read_text().splitlines()==["boot"]
    assert (root/"effects.log").read_text().splitlines()==effects
    if release: exercise_literal_seed(root,ini,env,port)
print("TENSEI_VERIFIED_FIXTURE_OK: sealed baseline used, state restored, one effect per POST")

if release:
    print("TENSEKAI_RELEASE_BRIDGE_OK: matched first POST snapshot, mismatch and stale deployment Classic, no replay on worker loss")
