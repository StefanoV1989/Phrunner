#!/usr/bin/env python3
"""Real package/systemd smoke test, only on a disposable GitHub-hosted VM."""
import hashlib,http.client,json,os,pathlib,shutil,subprocess,tempfile,time
assert os.geteuid()==0 and os.environ.get("SAKER_DISPOSABLE_CI")=="1"
ROOT=pathlib.Path(__file__).resolve().parents[1]
deb1=ROOT/"dist/sakerserver_0.0.1_amd64.deb"
deb2=ROOT/"dist/sakerserver_0.0.2_amd64.deb"
paths=[pathlib.Path(x) for x in ("/etc/saker","/var/lib/saker","/var/lib/saker-runtime","/opt/saker",
    "/usr/bin/sakerserver","/usr/local/bin/sakerserver","/usr/bin/tensekai","/usr/local/bin/tensekai","/usr/lib/sakerserver",
    "/usr/lib/systemd/system/sakerserver.service","/etc/systemd/system/sakerserver.service")]
assert not any(os.path.lexists(p) for p in paths), "nonempty host; refuse fixture"
def run(*args):
    result=subprocess.run(list(map(str,args)),text=True,capture_output=True,timeout=400)
    if result.returncode!=0:
        print(f"FAILED {args}: {result.returncode}\n{result.stdout}\n{result.stderr}",flush=True)
        result.check_returncode()
    return result.stdout.strip()
def systemctl(*args): return run("/usr/bin/systemctl",*args)
def get(host="fixture.test"):
    c=http.client.HTTPConnection("127.0.0.1",18243,timeout=3)
    try:
        c.request("GET","/",headers={"Host":host})
        r=c.getresponse()
        assert r.status==200,r.status
        return json.loads(r.read())
    finally:c.close()
def ready():
    assert systemctl("is-active","sakerserver.service")=="active"
    return int(systemctl("show","-p","MainPID","--value","sakerserver.service"))
installed=False
with tempfile.TemporaryDirectory(prefix="saker-apt-ci-",dir="/var/lib") as td:
    base=pathlib.Path(td);base.chmod(0o755)
    try:
        run("namei","-l","/var/lib")
        run("apt-get","install","-y",deb1);installed=True
        config=pathlib.Path("/etc/saker")
        state=pathlib.Path("/var/lib/saker")
        sha=hashlib.sha256(pathlib.Path("/usr/lib/sakerserver/release-manifest.json").read_bytes()).hexdigest()
        release=pathlib.Path("/var/lib/saker-runtime/releases")/sha
        assert not (config/"master.toml").exists()
        assert systemctl("show","-p","ActiveState","--value","sakerserver.service")=="inactive"
        app=base/"app";(app/"public").mkdir(parents=True)
        script=app/"public/index.php"
        script.write_text('<?php echo json_encode(["version"=>PHP_VERSION,"pid"=>getmypid()]);')
        uid=24143
        for p in (app,app/"public",script):os.chown(p,uid,uid)
        app.chmod(0o700);(app/"public").chmod(0o700);script.chmod(0o600)
        ini=config/"site.ini";ini.write_text("memory_limit=128M\n");ini.chmod(0o644)
        worker=config/"site.toml"
        worker.write_text(f'[server]\nlisten="127.0.0.1:18243"\nphp_threads=2\nmax_inflight=16\nhosts=["fixture.test"]\n[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ini))}\n')
        os.chown(worker,0,uid);worker.chmod(0o640)
        cfg=config/"master.toml"
        def vhost(*args):
            return run("/usr/bin/tensekai","vhost",args[0],config,*args[1:])
        def refused(*args):
            p=subprocess.run(["/usr/bin/tensekai","vhost",args[0],str(config),*args[1:]],capture_output=True,text=True,timeout=30)
            assert p.returncode!=0,(args,p.stdout,p.stderr)
        vhost("init")
        template=config/"master.template.toml"
        template.write_text(f'''listen="127.0.0.1:18243"
isolate_users=true
restart_workers=true
cgroup_parent="/sys/fs/cgroup/system.slice/sakerserver.service/sites"
process_state_dir="/var/lib/saker/processes"
[runtimes.php85]
binary={json.dumps(str(release/"phrunner"))}
php_version="8.5.13"
''')
        template.chmod(0o600)
        def fragment(name,host,worker,uid):
            f=config/"sites-available"/(name+".toml")
            f.write_text(f'''hosts=["{host}"]
runtime_id="php85"
config={json.dumps(str(worker))}
uid={uid}
gid={uid}
[limits]
cpu_millis=1000
memory_mib=512
pids_max=64
''')
            f.chmod(0o600)
            return f
        fragment("fixture","fixture.test",worker,uid)
        uid2=24144
        app2=base/"app2";(app2/"public").mkdir(parents=True)
        script2=app2/"public/index.php";script2.write_text('<?php echo json_encode(["version"=>PHP_VERSION,"pid"=>getmypid(),"site"=>"second"]);')
        for p in (app2,app2/"public",script2):os.chown(p,uid2,uid2)
        app2.chmod(0o700);(app2/"public").chmod(0o700);script2.chmod(0o600)
        worker2=config/"site2.toml"
        worker2.write_text(worker.read_text().replace("fixture.test","second.test").replace(str(app),str(app2)))
        os.chown(worker2,0,uid2);worker2.chmod(0o640)
        fragment("second","second.test",worker2,uid2)
        vhost("enable","fixture.toml");vhost("enable","second.toml")
        assert vhost("list").splitlines()==["fixture.toml","second.toml"]
        vhost("check")
        refused("publish","0"*64)
        assert not cfg.exists()
        vhost("publish","absent")
        first_digest=hashlib.sha256(cfg.read_bytes()).hexdigest()
        # Disable and restore offline; no accidental edits to an active listener.
        vhost("disable","second.toml");vhost("publish",first_digest)
        single_digest=hashlib.sha256(cfg.read_bytes()).hexdigest()
        vhost("restore",single_digest,first_digest)
        assert hashlib.sha256(cfg.read_bytes()).hexdigest()==first_digest
        vhost("enable","second.toml")
        bad=config/"sites-enabled"/"escape.toml"
        bad.symlink_to("/etc/shadow")
        refused("check");bad.unlink()
        fragment("duplicate","FIXTURE.test",worker,uid)
        vhost("enable","duplicate.toml");refused("check");vhost("disable","duplicate.toml")
        refused("enable","../fixture.toml")
        assert hashlib.sha256(cfg.read_bytes()).hexdigest()==first_digest
        systemctl("enable","--now","sakerserver.service")
        first=ready()
        assert get()["version"]=="8.5.13"
        assert get("second.test")["site"]=="second" and get("second.test")["pid"]!=get()["pid"]
        assert pathlib.Path("/sys/fs/cgroup/system.slice/sakerserver.service/supervisor/cgroup.procs").read_text().strip()==str(first)
        (state/"processes/fixture-state").write_text("preserve")
        before=cfg.read_bytes()
        run("apt-get","install","-y",deb2)
        second=ready()
        assert first!=second and get()["version"]=="8.5.13"
        assert get("second.test")["site"]=="second"
        assert cfg.read_bytes()==before and (state/"processes/fixture-state").read_text()=="preserve"
        assert not (state/".apt-restart-needed").exists()
        systemctl("restart","sakerserver.service")
        assert ready()!=second and get()["version"]=="8.5.13"
        run("dpkg","-r","sakerserver");installed=False
        assert cfg.read_bytes()==before and (state/"processes/fixture-state").read_text()=="preserve"
        assert release.is_dir()
        assert not os.path.lexists("/usr/bin/tensekai") and not os.path.lexists("/usr/bin/sakerserver")
        assert (config/"sites-available/second.toml").is_file()
        print("TENSEKAI_VHOST_PRODUCTION_OK",flush=True)
        print("SAKER_APT_SYSTEMD_OK",flush=True)
    except Exception:
        subprocess.run(["journalctl","-u","sakerserver.service","--no-pager","-n","150"],check=False)
        raise
    finally:
        # Only on the preflight-clean disposable VM. Never use this in production.
        if installed or pathlib.Path("/usr/lib/sakerserver").exists():subprocess.run(["dpkg","-r","sakerserver"],check=False)
        subprocess.run(["systemctl","stop","sakerserver.service"],check=False)
        subprocess.run(["systemctl","disable","sakerserver.service"],check=False)
        for path in ("/etc/saker","/var/lib/saker","/var/lib/saker-runtime"):
            p=pathlib.Path(path)
            if p.is_dir() and not p.is_symlink():shutil.rmtree(p)
        subprocess.run(["systemctl","daemon-reload"],check=False)
