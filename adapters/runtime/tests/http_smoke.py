"""Exercise the real portable PHP HTTP lifecycle without the native engine."""

import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent


class PortableHttpTest(unittest.TestCase):
    def test_mixed_entrypoints_and_exactly_once_posts(self):
        env = os.environ.copy()
        env.pop("TENSEKAI_RUNTIME_MODE", None)
        php = shutil.which(env.get("PHP", "php"))
        self.assertIsNotNone(php, "PHP CLI is required")
        with tempfile.TemporaryDirectory(prefix="tensekai-portable-") as tmp:
            journal = Path(tmp) / "journal"
            env["TENSEKAI_PORTABLE_TEST_JOURNAL"] = str(journal)
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                port = reservation.getsockname()[1]
            with (Path(tmp) / "server.log").open("w+b") as log:
                proc = subprocess.Popen(
                    [php, "-n", "-d", "display_errors=0", "-S", f"127.0.0.1:{port}", str(HERE / "http-router.php")],
                    stdout=log, stderr=subprocess.STDOUT, env=env,
                )

                def request(path, token=None):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                    try:
                        if token is None:
                            conn.request("GET", path)
                        else:
                            conn.request("POST", path, json.dumps({"token": token}), {
                                "Content-Type": "application/json",
                                "X-Runtime-Mode": "isekai",
                            })
                        response = conn.getresponse()
                        return response.status, response.read()
                    finally:
                        conn.close()

                try:
                    for _ in range(60):
                        if proc.poll() is not None:
                            self.fail("Portable PHP server exited before readiness")
                        try:
                            self.assertEqual(request("/plain"), (200, b"unregistered"))
                            break
                        except ConnectionRefusedError:
                            time.sleep(0.05)
                    else:
                        self.fail("Portable PHP server did not become ready")
                    for path, token in [("/split", "first"), ("/combined", "second")]:
                        status, payload = request(path, token)
                        self.assertEqual(status, 201)
                        self.assertEqual(json.loads(payload), ["fixture", token, 1])
                    self.assertEqual(request("/fail", "failed")[0], 500)
                    self.assertEqual(request("/plain"), (200, b"unregistered"))
                    status, payload = request("/split", "after-failure")
                    self.assertEqual((status, json.loads(payload)),
                                     (201, ["fixture", "after-failure", 1]))
                    self.assertEqual(journal.read_text().splitlines(),
                                     ["first", "second", "failed", "after-failure"])
                except Exception:
                    log.seek(0)
                    print(log.read().decode(errors="replace"))
                    raise
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()


if __name__ == "__main__":
    unittest.main()
