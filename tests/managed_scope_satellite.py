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
    valid = r"<?php \Tensekai\Runtime::run(static function(){return ['ready', 1];}, static function(){"
    valid += f"file_put_contents({json.dumps(str(marker))},'unexpected');" + "});"
    dynamic = valid.replace("return ['ready', 1];", f"file_put_contents({json.dumps(str(marker))},'unexpected');return ['ready', 1];")
    entry.write_text(valid)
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
    cli = Path("/opt/tensekai-ci/php-cli")
    for case, result in (("matching", "OK"), ("changed", "REFUSED"), ("disabled", "REFUSED"), ("dynamic", "OK")):
        helper.write_text("<?php echo 'dependency';")
        entry.write_text(dynamic if case == "dynamic" else valid)
        (app / "Madosho").write_text("isekai=false" if case == "disabled" else "isekai=true")
        manifest = (
            f'schema=1\nrelease_sha256="{hex_id}"\nruntime_sha256="{hex_id}"\n'
            'entrypoint="public/index.php"\n'
            f'entrypoint_sha256="{hashlib.sha256(entry.read_bytes()).hexdigest()}"\n'
            f'[dependencies]\n"dependency.php"="{hashlib.sha256(helper.read_bytes()).hexdigest()}"\n'
        )
        if case == "changed":
            helper.write_text("<?php echo 'changed';")
        fd = os.memfd_create("managed-scope", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        with os.fdopen(fd, "w+b") as scope:
            scope.write(b"TNSCOPE2" + b"A" * 32 + manifest.encode())
            scope.flush()
            fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
            master, satellite = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
            log_path = OUT / f"managed-pins-{case}.log"
            with master, satellite, log_path.open("wb") as log, cli.open("rb") as parser:
                env = dict(os.environ, PHRUNNER_HANDOFF_READY_ACK="1", TENSEKAI_MANAGED_SCOPE_FD=str(fd),
                           TENSEKAI_MANAGED_CLI_FD=str(parser.fileno()))
                proc = subprocess.Popen(
                    [BIN, "--handoff-fd", str(satellite.fileno()), "--config", cfg],
                    env=env, pass_fds=(fd, satellite.fileno(), parser.fileno()), stdout=log, stderr=subprocess.STDOUT,
                )
                try:
                    expected = f"TENSEKAI_MANAGED_FILE_PINS_{result}" + (" inputs=sealed" if result == "OK" else "")
                    plan = {"matching": "TENSEKAI_MANAGED_NEUTRAL_PLAN_OK",
                            "dynamic": "TENSEKAI_MANAGED_NEUTRAL_PLAN_REFUSED"}.get(case)
                    deadline = time.monotonic() + 12
                    while time.monotonic() < deadline:
                        assert proc.poll() is None, log_path.read_text()
                        observed = log_path.read_text()
                        if expected in observed and (plan is None or plan in observed):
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
    print("TENSEKAI_MANAGED_NEUTRAL_SEALED_PLAN_OK")
