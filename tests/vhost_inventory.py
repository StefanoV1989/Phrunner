#!/usr/bin/env python3
"""Offline production inventory preflight: no PHP or HTTP processes launched."""
import hashlib, os, pathlib, subprocess, sys, tempfile
assert os.geteuid()==0
master=pathlib.Path(sys.argv[1]).resolve(strict=True)
with tempfile.TemporaryDirectory(prefix="tensekai-vhosts-",dir="/var/lib") as td:
    root=pathlib.Path(td)
    def run(*args,ok=True):
        p=subprocess.run([str(master),"vhost",args[0],str(root),*args[1:]],capture_output=True,text=True,timeout=20)
        assert (p.returncode==0)==ok,(args,p.stdout,p.stderr)
        return p.stdout
    def put(path,text,mode=0o600):
        path.write_text(text);path.chmod(mode)
    run("init");run("init")
    put(root/"master.template.toml",'listen="127.0.0.1:18090"\nisolate_users=true\ncgroup_parent="/sys/fs/cgroup/unused"\n')
    def site(name,host,uid):
        worker=root/(name+"-worker.toml")
        put(worker,f'[server]\nlisten="127.0.0.1:18090"\nhosts=["{host}"]\n',0o640)
        os.chown(worker,0,uid)
        f=root/"sites-available"/(name+".toml")
        put(f,f'hosts=["{host}"]\nruntime="/usr/bin/true"\nconfig="{worker}"\nuid={uid}\ngid={uid}\n[limits]\ncpu_millis=1000\nmemory_mib=512\npids_max=64\n')
        return f
    site("a","a.test",24201);site("b","b.test",24202)
    run("enable","a.toml");run("enable","b.toml");run("check")
    assert run("list").splitlines()==["a.toml","b.toml"]
    active=root/"master.toml"
    def sha():return hashlib.sha256(active.read_bytes()).hexdigest()
    run("publish","absent");both=sha()
    run("publish","absent",ok=False)
    run("disable","b.toml");run("publish",both);single=sha();assert both!=single
    run("restore",single,both);assert sha()==both
    run("enable","b.toml");run("publish",both);assert sha()==both
    site("collision","A.test",24203);run("enable","collision.toml")
    run("check",ok=False);run("disable","collision.toml")
    site("sameuid","c.test",24201);run("enable","sameuid.toml")
    run("check",ok=False);run("disable","sameuid.toml")
    run("enable","../a.toml",ok=False)
    rogue=root/"sites-enabled/rogue.toml";rogue.symlink_to("/etc/shadow")
    run("check",ok=False);rogue.unlink()
    a=root/"sites-available/a.toml";a.chmod(0o666)
    run("check",ok=False);a.chmod(0o600)
    os.link(a,root/"hardlink");run("check",ok=False);(root/"hardlink").unlink()
    assert sha()==both
    # A tenant must never provision routes even when it knows their names.
    try:
        p=subprocess.run([str(master),"vhost","list",str(root)],user=24201,group=24201,extra_groups=[],capture_output=True)
    except PermissionError:
        pass # Runner checkout itself may be inaccessible to the fixture UID.
    else:
        assert p.returncode!=0
    print("TENSEKAI_VHOST_CONFIG_OK",flush=True)
