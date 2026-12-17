#!/usr/bin/env python3
"""Disposable stock WordPress + MySQL smoke through the normal Classic gateway."""
import http.client
import json
import os
from pathlib import Path
import re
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
        madosho = root / "Madosho"
        assert not madosho.exists()
        prepare = ROOT / "adapters/wordpress/prepare.php"
        generation = json.loads(sp.check_output([php,"-n",prepare,public], timeout=25))
        assert generation["adapter"] == "tensekai-wordpress" and generation["iseKaiCertified"] is False
        assert re.fullmatch(r"[0-9a-f]{64}",generation["generation"])
        config = root / "classic.toml"
        config.write_text('[server]\nlisten="127.0.0.1:18080"\nphp_threads=2\n'
                          f'[application]\nroot={json.dumps(str(root))}\npublic="public"\n'
                          f'[php]\nini={json.dumps(str(ROOT / "php.ini"))}\n'
                          'persistent=false\npersistent_auto=false\nentrypoints=["/index.php","/wp-login.php"]\n')
        with log_path.open("wb") as log:
            cmd = [ROOT / "target/release/phrunner", "--config", config]
            env=dict(os.environ,TENSEKAI_EXPERIMENTAL_INSPECTOR_PHP=str(php))
            with sp.Popen(cmd, env=env, stdout=log, stderr=sp.STDOUT) as server:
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

                    def observed(after=0):
                        until=time.monotonic()+10
                        while time.monotonic()<until:
                            assert server.poll() is None, log_path.read_text()
                            rows=re.findall(r"TENSEKAI_ADMISSION_SHADOW epoch=(\d+) candidates=(\d+) routes=(\d+)",log_path.read_text())
                            if rows:
                                epoch,count,routes=map(int,rows[-1])
                                if epoch>after and routes==2:
                                    assert count==0, rows[-1]
                                    return epoch
                            time.sleep(.04)
                        raise AssertionError(log_path.read_text())

                    epoch=observed()
                    pending=root/"Madosho.pending"
                    notice=b"isekai=true\n"
                    pending.write_bytes(notice)
                    pending.replace(madosho)
                    epoch=observed(epoch)
                    found=request("/?rest_route=/wp/v2/posts&per_page=3&_fields=id,title")
                    assert found[:2]==rest[:2] and json.loads(found[2])==payload
                    assert madosho.read_bytes()==notice
                    madosho.unlink()
                    observed(epoch)
                    print("TENSEKAI_WORDPRESS_UNQUALIFIED_OPT_IN_STAYS_CLASSIC_OK")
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
