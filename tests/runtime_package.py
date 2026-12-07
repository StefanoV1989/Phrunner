#!/usr/bin/env python3
"""Pinned native runtime package checks, with no publication or request work."""
import hashlib,os,pathlib,platform,shutil,subprocess,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
MASTER=ROOT/'target/master/release/phrunner-master'
assert os.geteuid()==0
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
with tempfile.TemporaryDirectory(prefix='saker-package-',dir='/var/lib') as td:
    base=pathlib.Path(td);base.chmod(0o755)
    for version,binary in [('8.4.28',ROOT/'target/php84/release/phrunner'),('8.5.13',ROOT/'target/release/phrunner')]:
        directory=base/version;directory.mkdir(mode=0o755)
        runtime=directory/'runtime';shutil.copyfile(binary,runtime);runtime.chmod(0o555)
        defaults=directory/'defaults.ini';defaults.write_text('memory_limit=256M\nprecision=14\ndate.timezone=UTC\n')
        manifest=directory/'manifest.toml'
        original=f'schema=1\nphp_version="{version}"\narchitecture="{platform.machine()}"\nbinary_sha256="{sha(runtime)}"\ndefaults_sha256="{sha(defaults)}"\n'
        manifest.write_text(original)
        def run(digest=None):
            return subprocess.run([str(MASTER),'runtime-package-check',str(manifest),digest or sha(manifest)],capture_output=True,text=True,timeout=20)
        r=run();assert r.returncode==0 and 'SAKER_RUNTIME_PACKAGE_VERIFIED' in r.stdout,(r.stdout,r.stderr)
        assert run('0'*64).returncode!=0
        defaults.write_text('memory_limit=999M\n')
        r=run();assert r.returncode!=0 and 'defaults checksum mismatch' in r.stderr,r.stderr
        defaults.write_text('memory_limit=256M\nprecision=14\ndate.timezone=UTC\n')
        manifest.write_text(original.replace(version,'0.0.0'))
        assert run().returncode!=0
        manifest.write_text(original.replace(sha(runtime),'0'*64))
        r=run();assert r.returncode!=0 and 'binary checksum mismatch' in r.stderr,r.stderr
        defaults.write_text('memory_limit=256M\nunknown_saker_directive=1\n')
        manifest.write_text(original.replace(original.split('defaults_sha256="')[1].split('"')[0],sha(defaults)))
        r=run();assert r.returncode!=0 and 'unregistered directives' in r.stderr,r.stderr
        defaults.write_text('memory_limit=256M\nprecision=14\ndate.timezone=UTC\n');manifest.write_text(original)
        runtime.chmod(0o755)
        assert run().returncode!=0
        runtime.chmod(0o555)
        assert run().returncode==0
print('SAKER_RUNTIME_PACKAGE_OK exact binary, PHP version, architecture, defaults, integrity and immutable mode',flush=True)
