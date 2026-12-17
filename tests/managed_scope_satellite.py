#!/usr/bin/env python3
"""Exercise managed pin verification in the real satellite, without HTTP."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "target/release/phrunner"
OUT = ROOT / "benchmark-results/auto-registration"
OUT.mkdir(parents=True, exist_ok=True)

with tempfile.TemporaryDirectory(prefix="tensekai-managed-pins-") as temp:
    app = Path(temp).resolve()
    public = app / "public"
    public.mkdir()
    marker = app / "never-run"
    entry = public / "index.php"
    entry.write_text(f"<?php file_put_contents({json.dumps(str(marker))},'unexpected');")
    helper = app / "dependency.php"
    helper.write_text("<?php echo 'dependency';")
    (app / "Madosho").write_text("isekai=true")
    cfg = app / "managed.toml"
    cfg.write_text(
        '[server]\nlisten="127.0.0.1:18087"\nphp_threads=1\nhosts=["scope.test"]\n'
        f'[application]\nroot={json.dumps(str(app))}\n'
        f'[php]\nini={json.dumps(str(ROOT / "php.ini"))}\nentrypoints=["/index.php"]\n'
    )
    hex_id = "a" * 64
    manifest = (
        f'schema=1\nrelease_sha256="{hex_id}"\nruntime_sha256="{hex_id}"\n'
        'entrypoint="public/index.php"\n'
        f'entrypoint_sha256="{hashlib.sha256(entry.read_bytes()).hexdigest()}"\n'
        f'[dependencies]\n"dependency.php"="{hashlib.sha256(helper.read_bytes()).hexdigest()}"\n'
    )
    # Tests use the same sealed binary format and handoff startup as the
    # master, but do not require a privileged/root process or cgroup here.
    for case, result in (("matching", "OK"), ("changed", "REFUSED"), ("disabled", "REFUSED")):
        if case == "changed":
            helper.write_text("<?php echo 'changed';")
        if case == "disabled":
            helper.write_text("<?php echo 'dependency';")
            (app / "Madosho").write_text("isekai=false")
        fd = os.memfd_create("managed-scope", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        with os.fdopen(fd, "w+b") as scope:
            scope.write(b"TNSCOPE2" + b"A" * 32 + manifest.encode())
            scope.flush()
            fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
            master, satellite = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
            log_path = OUT / f"managed-pins-{case}.log"
            with master, satellite, log_path.open("wb") as log:
                env = dict(os.environ, PHRUNNER_HANDOFF_READY_ACK="1", TENSEKAI_MANAGED_SCOPE_FD=str(fd))
                proc = subprocess.Popen(
                    [BIN, "--handoff-fd", str(satellite.fileno()), "--config", cfg],
                    env=env, pass_fds=(fd, satellite.fileno()), stdout=log, stderr=subprocess.STDOUT,
                )
                try:
                    expected = f"TENSEKAI_MANAGED_FILE_PINS_{result}" + (" inputs=sealed" if case == "matching" else "")
                    deadline = time.monotonic() + 12
                    while time.monotonic() < deadline:
                        assert proc.poll() is None, log_path.read_text()
                        if expected in log_path.read_text():
                            break
                        time.sleep(.03)
                    else:
                        raise AssertionError(log_path.read_text())
                    assert not marker.exists()
                finally:
                    if proc.poll() is None:
                        proc.send_signal(signal.SIGTERM)
                        try:
                            proc.wait(timeout=8)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait()
    print("TENSEKAI_MANAGED_SATELLITE_PINS_OK")
