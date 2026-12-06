#!/usr/bin/env python3
"""Check native management-only inventory against live embedded SAPI."""
import os,pathlib,subprocess,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
BINARIES=[(ROOT/'target/php84/release/phrunner','8.4.28'),(ROOT/'target/release/phrunner','8.5.13')]
assert os.geteuid()!=0
for binary,version in BINARIES:
    def command(*args,**kwargs):
        return subprocess.run([str(binary),*args],capture_output=True,text=True,timeout=15,**kwargs)
    assert command('--php-version').stdout.strip()==version
    with tempfile.TemporaryDirectory() as td:
        p=pathlib.Path(td)
        (p/'php.ini').write_text('memory_limit=777M\n')
        env=dict(os.environ,PHPRC=td,PHP_INI_SCAN_DIR=td)
        names=command('--ini-inventory',cwd=td,env=env)
        assert names.returncode==0,(names.stdout,names.stderr)
        keys=names.stdout.splitlines()
        assert len(keys)==len(set(keys)) and {'memory_limit','precision','date.timezone','opcache.enable'}<=set(keys),keys
        defaults=command('--ini-defaults',cwd=td,env=env)
        assert defaults.returncode==0,(defaults.stdout,defaults.stderr)
        vals=dict(line.split('=',1) for line in defaults.stdout.splitlines())
        assert {'memory_limit','precision','date.timezone'}<=vals.keys() and set(vals)<=set(keys),vals
        assert vals['memory_limit']!='777M',vals
        assert defaults.stdout==command('--ini-defaults').stdout
        assert command('--ini-inventory','extra').returncode!=0
print('PHRUNNER_PHP_INI_INVENTORY_OK exact built-in directive names and portable startup defaults, isolated from cwd/environment',flush=True)
