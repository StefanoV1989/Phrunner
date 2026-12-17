#!/usr/bin/env python3
"""Disposable, same-runner WordPress comparison. Never deploy these CI arms."""
import contextlib
from functools import partial
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess as sp
from types import SimpleNamespace
import uuid
import time

from wordpress_comparison import REQUIRED, Workload, compare
from wordpress_metrics import counters, docker_cgroup, run_http_sample

HOST = "127.0.0.1:18080"
DB = "tensekai-wp-ci-db"
MEM = 2 * 1024**3
IMAGES = {"nginx-fpm": "tensekai-wp-ref-fpm", "frankenphp-classic": "tensekai-wp-ref-franken",
          "apache-fpm": "tensekai-wp-ref-apache", "cairo-classic": "saker-competitive-native"}
MODES = (*REQUIRED, "apache-fpm", "cairo-classic")
POLICY = """opcache.enable=1
opcache.enable_cli=1
opcache.validate_timestamps=0
opcache.file_update_protection=0
opcache.memory_consumption=128
opcache.jit=tracing
opcache.jit_buffer_size=128M
memory_limit=128M
max_execution_time=0
max_input_time=-1
display_errors=0
log_errors=1
variables_order=GPCS
realpath_cache_size=0
session.auto_start=0
date.timezone=UTC
"""
NGINX = r"""user www-data;
worker_processes 4;
error_log stderr warn;
pid /tmp/nginx-wp.pid;
events { worker_connections 1024; }
http {
  access_log off;
  server {
    listen 127.0.0.1:18080;
    root /wp;
    index index.php;
    location = / { rewrite ^ /index.php last; }
    location / { try_files $uri $uri/ /index.php?$query_string; }
    location ~ \.php$ {
      try_files $uri =404;
      include /etc/nginx/fastcgi_params;
      fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
      fastcgi_param HTTP_HOST $http_host;
      fastcgi_pass 127.0.0.1:19000;
    }
  }
}
"""
APACHE = r"""<VirtualHost 127.0.0.1:18080>
    # Match the other persistent HTTP/1.1 listeners; avoid forced connection rotation.
    KeepAlive On
    MaxKeepAliveRequests 0
    KeepAliveTimeout 15
    DocumentRoot /wp
    DirectoryIndex index.php
    <Directory /wp>
        AllowOverride None
        Require all granted
        FallbackResource /index.php
    </Directory>
    <FilesMatch "\.php$">
        SetHandler "proxy:fcgi://127.0.0.1:19000"
    </FilesMatch>
    ErrorLog /dev/stderr
</VirtualHost>
"""
FPM = """[www]
listen=127.0.0.1:19000
pm=static
pm.max_children=4
pm.max_requests=0
clear_env=no
catch_workers_output=yes
access.log=/dev/null
"""
CADDY = """{
  auto_https off
  admin off
  frankenphp {
    num_threads 4
    max_threads 4
  }
}
http://127.0.0.1:18080 {
  root * /wp
  php_server
}
"""
NATIVE_VARS = ("GITHUB_ACTIONS", "TENSEKAI_CI_MANAGED_WORDPRESS",
               "TENSEKAI_CI_CLASSIC_GATEWAY", "TENSEKAI_CI_VERIFIED_OWNER_BINARY",
               "TENSEI_FIXTURE_LIBDIR")


def checked(*cmd):
    return sp.check_output(cmd, text=True, timeout=60).strip()


def hash_file(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prove(workload):
    with contextlib.closing(http.client.HTTPConnection("127.0.0.1", 18080, timeout=65)) as conn:
        conn.putrequest("GET", workload.path, skip_accept_encoding=True)
        conn.putheader("Connection", "close")
        conn.endheaders()
        r = conn.getresponse()
        data = r.read(262145)
        if r.status != workload.status or len(data) > 262144 or workload.marker.encode() not in data:
            raise ValueError(f"invalid {workload.name} HTTP {r.status}, bytes={len(data)}")
        ctype = r.getheader("Content-Type", "").lower().replace(" ", "")
        if not ctype.startswith("text/html"):
            raise ValueError(f"invalid MIME type for {workload.name}: {ctype}")
        accel = r.getheader("X-Tensekai-Bench-Accel")
        if accel != "1:1:5":
            raise ValueError(f"{workload.name}: expected live OPcache and tracing JIT (1:1:5), got {accel!r}")
        route = "isekai" if r.getheader("X-Tensekai-Boot") is not None else "classic"
        return hashlib.sha256(ctype.encode() + b"\0" + data).hexdigest(), route


def wait_ready(check, wait_seconds=20):
    deadline = time.monotonic()+wait_seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.1)
    raise RuntimeError("benchmark arm did not become ready")


def is_listening():
    with socket.socket() as sock:
        sock.settimeout(.2)
        return sock.connect_ex(("127.0.0.1", 18080)) == 0


def group_path(scope):
    root = Path("/sys/fs/cgroup").resolve(strict=True)
    if not scope.startswith("/system.slice/") or scope.count("/") != 2:
        raise ValueError(f"unexpected measurement group: {scope}")
    group = (root / scope.lstrip("/")).resolve(strict=True)
    if root not in group.parents:
        raise ValueError("invalid native cgroup")
    counters(group)
    return group


def budget(group, cpus):
    mem = int((group/"memory.max").read_text().strip())
    swap = (group/"memory.swap.max").read_text().strip()
    effective = (group/"cpuset.cpus.effective").read_text().strip()
    allowed = set()
    for part in effective.split(","):
        first, _, last = part.partition("-")
        allowed.update(range(int(first), (int(last) if last else int(first)) + 1))
    if mem != MEM or swap != "0" or allowed != set(cpus):
        raise RuntimeError(f"unequal resource budget: cpus={effective}, memory={mem}, swap={swap}")
    return {"cpus": sorted(allowed), "memory_bytes": mem, "swap_bytes": 0}


class Driver:
    def __init__(self, base, app, php, binary, cpus, clients):
        self.base, self.app, self.php, self.binary, self.cpus = base, app, php, binary, cpus
        self.cpuarg = ",".join(map(str, cpus))
        self.clients = clients
        self.db_group = docker_cgroup(DB)
        self.db_limits = budget(self.db_group, self.cpus)
        self.db_image = checked("docker", "inspect", "-f", "{{.Image}}", DB)
        self.stock_sha = (base/"wordpress/wordpress-sha256.txt").read_text().strip()
        self.db_version = (base/"wordpress/db-version.txt").read_text().strip().split()
        self.php_version = checked(str(php), "-n", "-r", "echo PHP_VERSION;")
        self.fixture_sha = hash_file(app/"wp-config.php")
        self.marker_sha = hash_file(app/"wp-content/mu-plugins/tensekai-ci-request-marker.php")
        self.seq = 0

    @contextlib.contextmanager
    def native(self, mode, out, *, hosting_next=False, realpath=False):
        for item in ("offer", "expected"):
            source = self.base/f"supervisor-wordpress-{item}.bin"
            shutil.copyfile(source,out/source.name)
        unit = "tensekai-wp-" + uuid.uuid4().hex[:12] + ".service"
        args = ["sudo","systemd-run","--quiet","--wait","--collect","--pipe",
                "--unit",unit,"--uid",str(os.getuid()),"--gid",str(os.getgid()),
                "--working-directory",os.getcwd(),"-p",f"AllowedCPUs={self.cpuarg}",
                "-p",f"MemoryMax={MEM}","-p","MemorySwapMax=0","-p","KillMode=control-group"]
        environ = {k: os.environ[k] for k in NATIVE_VARS}
        environ.update(TENSEKAI_CI_WP_HTTP_COMPARE="1", TENSEKAI_CI_WP_PERFORMANCE="1", TENSEKAI_CI_WP_BENCH_ARM=mode,
                       TENSEKAI_CI_OWNER_TEST_OUTPUT=str(out))
        if hosting_next:
            environ["TENSEKAI_CI_WP_HOSTING_NEXT"]="1"
            if realpath:environ["TENSEKAI_CI_WP_BENCH_REALPATH"]="1"
        args += [f"--setenv={k}={v}" for k,v in environ.items()]
        args += [str(self.binary),"supervisor::owner_fixture::wordpress_comparison_serve_one_arm",
                 "--ignored","--exact","--nocapture"]
        with (out/"service.log").open("w") as log:
            proc = sp.Popen(args,stdout=log,stderr=sp.STDOUT)
            try:
                ready = out/"wordpress-bench-ready"
                def live():
                    if proc.poll() is not None:
                        raise RuntimeError(f"{mode} stopped during startup; see {out}/service.log")
                    return ready.is_file() and ready.read_text().strip() == mode and is_listening()
                try:
                    wait_ready(live, wait_seconds=260)
                except Exception:
                    for filename in ("service.log", "wordpress-bench-owner.log", "rust-supervisor-wordpress-gateway.log"):
                        path = out / filename
                        if path.is_file():
                            print(f"--- {filename} ---\n{path.read_text(errors='replace')[-12000:]}", flush=True)
                    raise
                control = checked("systemctl","show","-p","ControlGroup","--value",unit)
                manifest = {"php_cli_version":self.php_version,
                            "classic_gateway_sha256":hash_file(environ["TENSEKAI_CI_CLASSIC_GATEWAY"]),
                            "native_owner_sha256":hash_file(environ["TENSEKAI_CI_VERIFIED_OWNER_BINARY"]) if mode=="isekai" else None,
                            "deployment":"CI-only attested Unix owner" if mode=="isekai" else "Classic embedded gateway",
                            "classic_gateway_threads":1 if mode=="isekai" else 4,
                            "isekai_owner_threads":4 if mode=="isekai" else 0}
                yield group_path(control), manifest
            finally:
                (out/"stop-wordpress-bench-arm").touch()
                try:
                    code=proc.wait(timeout=65 if hosting_next else 20)
                except sp.TimeoutExpired:
                    sp.run(["sudo","systemctl","stop",unit], timeout=15, check=False)
                    proc.kill()
                    proc.wait()
                    raise
            if code:
                raise RuntimeError(f"{mode} exited with {code}; see {out}/service.log")

    @contextlib.contextmanager
    def reference(self, mode, out):
        image = checked("docker","image","inspect","-f","{{.Id}}",IMAGES[mode])
        name = "tensekai-wp-ref-" + uuid.uuid4().hex[:12]
        configs = {"zzzz-tensekai.ini": POLICY}
        command = []
        cairo = None
        if mode == "nginx-fpm":
            configs.update({"nginx.conf":NGINX, "zzzz-benchmark.conf": FPM})
            extras = {"nginx.conf":"/etc/nginx/nginx.conf","zzzz-benchmark.conf":"/usr/local/etc/php-fpm.d/zzzz-benchmark.conf"}
        elif mode == "apache-fpm":
            configs.update({"ports.conf":"Listen 127.0.0.1:18080\n", "wp.conf":APACHE, "zzzz-benchmark.conf":FPM})
            extras = {"ports.conf":"/etc/apache2/ports.conf","wp.conf":"/etc/apache2/sites-enabled/000-default.conf",
                      "zzzz-benchmark.conf":"/usr/local/etc/php-fpm.d/zzzz-benchmark.conf"}
            command = ["sh","-ec","php-fpm -D; exec apache2ctl -D FOREGROUND"]
        elif mode == "cairo-classic":
            cairo = Path(os.environ["TENSEKAI_WP_CAIRO_BINARY"]).resolve(strict=True)
            extras = {}
            command = ["/opt/cairo","serve","/wp","--listen","127.0.0.1:18080","--threads","4",
                       "--php-ini","/usr/local/etc/php/conf.d/zzzz-tensekai.ini"]
        else:
            configs["Caddyfile"] = CADDY
            extras = {"Caddyfile":"/etc/caddy/Caddyfile"}
        for path,data in configs.items():
            (out/path).write_text(data)
        mounts = {"zzzz-tensekai.ini":"/usr/local/etc/php/conf.d/zzzz-tensekai.ini",**extras}
        cmd=["docker","run","--detach","--name",name,"--network","host","--cpuset-cpus",self.cpuarg,
             "--memory",str(MEM),"--memory-swap",str(MEM),"--pids-limit","512",
             "-v",f"{self.app}:/wp:ro"]
        for file,path in mounts.items():
            cmd += ["-v",f"{out/file}:{path}:ro"]
        if cairo is not None:
            cmd += ["-v",f"{cairo}:/opt/cairo:ro"]
        try:
            checked(*cmd,image,*command)
            def live():
                state = checked("docker","inspect","-f","{{.State.Status}}",name)
                if state != "running":
                    raise RuntimeError(f"{mode} container is {state}; see {out}/container.log")
                return is_listening()
            wait_ready(live)
            if cairo is not None:
                reported = checked("docker","exec",name,"/opt/cairo","php","-v")
                match = re.search(r"PHP (8\.5\.\d+)",reported)
                if not match: raise ValueError(f"Cairo PHP version not comparable: {reported}")
                version = match[1]
            else:
                version = checked("docker","exec",name,"php","-r","echo PHP_VERSION;")
            if not re.fullmatch(r"8\.5\.\d+",version):
                raise ValueError(f"{mode} PHP version not comparable: {version}")
            yield docker_cgroup(name), {"deployment":"reference Classic","image_id":image,"php_cli_version":version,
                "scope":"internal diagnostic; isolation not equivalent" if cairo else "classic comparison",
                "cairo_binary_sha256":hash_file(cairo) if cairo else None}
        finally:
            with (out/"container.log").open("w") as log:
                sp.run(["docker","logs","--tail","1000",name],stdout=log,stderr=sp.STDOUT,timeout=10,check=False)
            sp.run(["docker","rm","-f",name],stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=15,check=False)

    @contextlib.contextmanager
    def arm(self, mode):
        if is_listening():
            raise RuntimeError("benchmark listener still occupied by another arm")
        out = self.base/"comparison"/f"arm-{self.seq:02d}-{mode}"
        self.seq += 1
        out.mkdir(parents=True)
        context = self.native(mode.removeprefix("tensekai-"),out) if mode.startswith("tensekai-") else self.reference(mode,out)
        with context as (group, manifest):
            manifest.update(runtime_budget=budget(group,self.cpus), database_budget=self.db_limits,
                            database_image=self.db_image, database_version_and_durability=self.db_version,
                            wp_archive_sha256=self.stock_sha, wp_config_sha256=self.fixture_sha,
                            wp_identical_marker_sha256=self.marker_sha,
                            opcache="enabled (HTTP verified)",jit="tracing (HTTP verified)",php_slots_per_arm=4,
                            isekai_verified_epoch=128 if mode=="tensekai-isekai" else None,
                            load_cpus=self.clients, shared_load_cpu=bool(set(self.cpus)&set(self.clients)))
            yield SimpleNamespace(origin="http://"+HOST, host=HOST, runtime_groups=(group,),
                                  db_group=self.db_group, prove=prove, manifest=manifest)
        if is_listening():
            raise RuntimeError(f"{mode} left a listener behind")


def main():
    assert os.environ.get("GITHUB_ACTIONS") == "true" and os.getuid() != 0
    base = Path(os.environ["TENSEKAI_CI_OWNER_TEST_OUTPUT"]).resolve(strict=True)
    app = Path(os.environ["TENSEKAI_CI_MANAGED_WORDPRESS"]).resolve(strict=True)
    php = Path(os.environ["TENSEKAI_WP_BENCH_PHP"]).resolve(strict=True)
    binary = Path(os.environ["TENSEKAI_WP_BENCH_TEST_BINARY"]).resolve(strict=True)
    cpus = sorted(os.sched_getaffinity(0))
    if len(cpus)<4:
        raise RuntimeError("requires at least four logical CPUs for matched server budget")
    server = cpus[:4]
    clients = cpus[4:] or server  # same-runner load shares the four CPUs when no extras exist
    checked("docker","update","--cpuset-cpus",",".join(map(str,server)),
            "--memory",str(MEM),"--memory-swap",str(MEM),DB)
    stock=json.loads((base/"wordpress-stock/native-reference.json").read_text())
    post=next(uri for uri,record in stock.items() if uri.startswith("/?p=") and record["status"]==200)
    workloads=tuple(Workload(name,path,"TensekaiFixture")
                    for name,path in (("home","/"),("post",post),("search","/?s=TensekaiFixture")))
    driver=Driver(base,app,php,binary,server,clients)
    result=compare(launcher=driver.arm,modes=MODES,workloads=workloads,output=base/"comparison",
        not_applicable={"frankenphp-worker":"No qualified stock WordPress persistent worker adapter; do not relabel Classic.",
                        "roadrunner":"No qualified stock WordPress HTTP worker adapter; do not benchmark a synthetic callback."},
        load_cpus=",".join(map(str,clients)),repeats=2,concurrency=(1,25,64),seconds=10,
        measure=partial(run_http_sample,report_socket_errors=True),
        optional_modes=("apache-fpm","cairo-classic"))
    report=json.loads((base/"comparison/wordpress-comparison.json").read_text())
    eligible=set(MODES)-set(report["optional_failures"])
    expected={(mode,w.name,n) for mode in eligible for w in workloads for n in (1,25,64)}
    actual={(r["mode"],r["load"],r["concurrency"]) for r in result}
    if actual!=expected or any(r["runs"]!=2 for r in result):
        raise RuntimeError(f"incomplete qualified matrix: {expected-actual}")
    dirty=[r for r in result if not r["clean_transport"]]
    for r in dirty:
        print(f"::warning::{r['mode']}/{r['load']}/C{r['concurrency']}: {r['socket_errors_total']} socket errors; diagnostic only, not ranked",flush=True)
    if report["optional_failures"] or dirty:
        print("TENSEKAI_WP_MATRIX_COMPLETE_WITH_REPORTED_DIAGNOSTICS",flush=True)
    else:
        print("TENSEKAI_WP_MATCHED_MATRIX_COMPLETE",flush=True)


if __name__=="__main__":
    main()
