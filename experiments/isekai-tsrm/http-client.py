#!/usr/bin/env python3
"""Drive actual HTTP over TCP. All width clients are sent before any response read."""
import http.client
import os
import select
import socket
import subprocess
import sys
from pathlib import Path
from time import monotonic

binary, rounds, width, mode = sys.argv[1:]
rounds, width = int(rounds), int(width)
env = dict(os.environ, ISEKAI_HTTP_FIXTURE=str(Path(__file__).with_name("http-fixture.php").resolve()))
p = subprocess.Popen([binary, str(rounds), str(width), mode], stdout=subprocess.PIPE, text=True, env=env)
clients = []
cancelled = 0
started = monotonic()
try:
    if not select.select([p.stdout], [], [], 30)[0]:
        raise RuntimeError("server readiness deadline")
    line = p.stdout.readline().strip()
    assert line.startswith("ISEKAI_HTTP_READY "), line
    port = int(line.split()[1])
    for generation in range(rounds):
        for slot in range(width):
            token = generation * width + slot + 1
            cancel = int(token % 7 == 0)
            body = f"value=b{token}".encode()
            wire = (f"POST /isekai?token={token}&cancel={cancel} HTTP/1.1\r\n"
                    f"Host: 127.0.0.1\r\nX-Probe: h{token}\r\nCookie: probe=c{token}\r\n"
                    f"Content-Type: application/x-www-form-urlencoded\r\nContent-Length: {len(body)}\r\n"
                    "Connection: close\r\n\r\n").encode() + body
            client = socket.create_connection(("127.0.0.1", port), timeout=10)
            clients.append((client, token, cancel))
            client.sendall(wire)
        # Reverse receive order, independently of server readiness.
        for client, token, cancel in reversed(clients):
            response = http.client.HTTPResponse(client)
            response.begin()
            assert response.status == (409 if cancel else 201), (token, response.status)
            assert response.headers.get_all("X-Isekai-Token") == [str(token)], (token, response.headers)
            assert response.headers.get_all("Set-Cookie") == [f"probe=r{token}"], (token, response.headers)
            assert response.getheader("Content-Type") == "text/plain;charset=UTF-8" or response.getheader("Content-Type").split(";")[0].strip() == "text/plain"
            expected = f"cancel:{token}" if cancel else f"start:{token}|end:{token}"
            assert response.read() == expected.encode(), (token, expected)
            response.close()
            client.close()
            cancelled += cancel
        clients.clear()
    output, _ = p.communicate(timeout=30)
    print(output, end="")
    assert p.returncode == 0, p.returncode
    marker = f"ISEKAI_HTTP_GATE_OK width={width} rounds={rounds} mode={mode} completed={rounds*width} cancelled={cancelled}"
    assert marker in output, output
    print(f"ISEKAI_HTTP_CLIENT_OK completed={rounds*width} cancelled={cancelled} elapsed_s={monotonic()-started:.3f}")
finally:
    for client, _, _ in clients:
        client.close()
    if p.poll() is None:
        p.kill()
        p.wait()
