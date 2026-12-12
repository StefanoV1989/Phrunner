#!/usr/bin/env python3
"""Local staging acceptance; only a disposable /var/lib subtree is mutated."""
import hashlib,json,os,pathlib,shutil,subprocess,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
PACKAGE=ROOT/"dist/phrunner-linux-x86_64"
MASTER=ROOT/"target/master/release/phrunner-master"
assert os.geteuid()==0
sha=hashlib.sha256((PACKAGE/"release-manifest.json").read_bytes()).hexdigest()
def stage(source,store,digest=sha):
    return subprocess.run([str(MASTER),"installer","stage",str(source),digest,str(store)],capture_output=True,text=True,timeout=60)
with tempfile.TemporaryDirectory(prefix="saker-installer-ci-",dir="/var/lib") as td:
    base=pathlib.Path(td);base.chmod(0o755)
    store=base/"releases";store.mkdir(mode=0o755)
    r=stage(PACKAGE,store);assert r.returncode==0,r.stderr
    dest=store/sha
    assert json.loads(r.stdout)=={"staged":True,"destination":str(dest),"active":False}
    for name,mode in [("phrunner",0o555),("phrunner-master",0o555),("php-cli",0o555),("sakerserver",0o555),("php.ini",0o644),("release-manifest.json",0o644)]:
        p=dest/name
        assert p.stat().st_uid==0 and p.stat().st_mode&0o777==mode
        assert p.read_bytes()==(PACKAGE/name).read_bytes()
    before=dest.stat().st_ino
    assert stage(PACKAGE,store).returncode!=0
    assert dest.stat().st_ino==before
    blocked=base/"blocked";blocked.mkdir()
    (blocked/sha).symlink_to(base/"absent")
    assert stage(PACKAGE,blocked).returncode!=0 and (blocked/sha).is_symlink()
    unsafe=base/"unsafe";unsafe.mkdir();unsafe.chmod(0o777)
    assert stage(PACKAGE,unsafe).returncode!=0 and not list(unsafe.iterdir())
    bad=base/"bad";bad.mkdir()
    for name in ["phrunner","phrunner-master","php-cli","sakerserver","php.ini","release-manifest.json"]:
        shutil.copy2(PACKAGE/name,bad/name)
    (bad/"php.ini").write_text("tampered")
    empty=base/"empty";empty.mkdir()
    assert stage(bad,empty).returncode!=0 and not list(empty.iterdir())
    assert not any(p.name.startswith(".stage-") for p in store.iterdir())
    print("SAKER_INSTALLER_STAGE_OK")
