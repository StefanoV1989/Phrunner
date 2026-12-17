#!/usr/bin/env python3
"""Disposable stock WordPress + MySQL smoke through the normal Classic gateway."""
import http.client
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "wordpress-classic-results"
assert os.environ.get("GITHUB_ACTIONS") == "true", "CI-only disposable MySQL fixture"
OUT.mkdir(exist_ok=True)


def request(path):
    connection = http.client.HTTPConnection("127.0.0.1", 18080, timeout=10)
    try:
        connection.request("GET", path)
        reply = connection.getresponse()
        return reply.status, reply.headers.get_content_type(), reply.read()
    finally:
        connection.close()


with tempfile.TemporaryDirectory(prefix="tensekai-wordpress-classic-") as tmp:
    root = Path(tmp)
    public = root / "public"
    php = ROOT / ".build/php/bin/php"
    log_path = OUT / "classic.log"
    try:
        sp.run([sys.executable, ROOT / "experiments/isekai-memory/wordpress-fixture.py", public, php, OUT],
               check=True, timeout=250)
        assert not (root / "Madosho").exists()
        config = root / "classic.toml"
        config.write_text('[server]\nlisten="127.0.0.1:18080"\nphp_threads=2\n'
                          f'[application]\nroot={json.dumps(str(root))}\npublic="public"\n'
                          f'[php]\nini={json.dumps(str(ROOT / "php.ini"))}\n'
                          'persistent=false\npersistent_auto=false\nentrypoints=["/index.php","/wp-login.php"]\n')
        with log_path.open("wb") as log:
            cmd = [ROOT / "target/release/phrunner", "--config", config]
            with sp.Popen(cmd, stdout=log, stderr=sp.STDOUT) as server:
                try:
                    for _ in range(150):
                        assert server.poll() is None, log_path.read_text()
                        try:
                            home = request("/")
                            break
                        except OSError:
                            time.sleep(.05)
                    else:
                        raise AssertionError(log_path.read_text())
                    search = request("/?s=TensekaiFixture")
                    rest = request("/?rest_route=/wp/v2/posts&per_page=3&_fields=id,title")
                    login = request("/wp-login.php")
                    missing = request("/?p=999999")
                    assert home[0:2] == (200, "text/html") and b"TensekaiFixture" in home[2], home[:2]
                    assert search[0:2] == (200, "text/html") and b"TensekaiFixture" in search[2], search[:2]
                    payload = json.loads(rest[2])
                    assert rest[:2] == (200, "application/json") and len(payload) == 3, rest[:2]
                    assert {row["title"]["rendered"] for row in payload} == {f"TensekaiFixture {i}" for i in range(3)}
                    assert login[0:2] == (200, "text/html") and b"user_login" in login[2], login[:2]
                    assert missing[0] == 404, missing[:2]
                finally:
                    if server.poll() is None:
                        server.terminate()
                        try:
                            server.wait(timeout=10)
                        except sp.TimeoutExpired:
                            server.kill()
                            server.wait()
        print("TENSEKAI_WORDPRESS_CLASSIC_HTTP_OK home search rest login not-found")
    finally:
        sp.run(["docker", "rm", "-f", "tensekai-wp-ci-db"], check=False, capture_output=True, timeout=20)
