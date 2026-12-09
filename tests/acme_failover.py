#!/usr/bin/env python3
"""Offline manual-primary failover selection and publication; no CA network."""
import os,pathlib,subprocess,tempfile,json,tomllib
ROOT=pathlib.Path(__file__).resolve().parents[1]
MASTER=ROOT/'target/master/release/phrunner-master'
assert os.geteuid()==0
with tempfile.TemporaryDirectory(prefix='saker-failover-',dir='/var/lib') as td:
    base=pathlib.Path(td);base.chmod(0o755)
    def pair(name,days,host='a.test'):
        cert=base/(name+'.pem');key=base/(name+'.key')
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days',str(days),'-subj','/CN='+host,'-addext','subjectAltName=DNS:'+host,'-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
        key.chmod(0o600);cert.chmod(0o644)
        return cert,key
    primary,primary_key=pair('primary',1)
    standby,standby_key=pair('standby',90)
    replacement,replacement_key=pair('replacement',90)
    wrong,wrong_key=pair('wrong',90,'wrong.test')
    ca=base/'ca.pem';ca.write_bytes(primary.read_bytes()+standby.read_bytes()+replacement.read_bytes()+wrong.read_bytes());ca.chmod(0o644)
    d=base/'a';d.mkdir(mode=0o755)
    webroot=d/'acme';(webroot/'.well-known/acme-challenge').mkdir(parents=True)
    rev=d/'site-v1.toml'
    q=lambda p:json.dumps(str(p))
    rev.write_text('[server]\nlisten="0.0.0.0:443"\nhosts=["a.test"]\n[server.tls]\ncertificate='+q(primary)+'\nprivate_key='+q(primary_key)+'\n');rev.chmod(0o640)
    marker=d/'active.marker';last=d/'.active.marker.last-good'
    for p in (marker,last):p.write_text(rev.name+'\n');p.chmod(0o600)
    config=base/'master.toml'
    fixed='listen="0.0.0.0:443"\nhttp_listen="0.0.0.0:80"\ntls=true\npublic_tls=true\nisolate_users=true\n[[sites]]\nhosts=["a.test"]\ntransport="https"\nruntime_id="php85"\ngid=23301\nconfig='+q(rev)+'\nacme_webroot='+q(webroot)+'\n'
    def write(pc=primary,pk=primary_key,sc=standby,sk=standby_key,margin=1440,restore=True,extra=''):
        policy='[sites.acme_fallback]\nemail="admin@example.com"\nprimary_certificate='+q(pc)+'\nprimary_private_key='+q(pk)+'\ntrust_ca='+q(ca)+'\nactivation_margin_minutes='+str(margin)+'\nauto_restore='+str(restore).lower()+'\n'
        if sc is not None:policy+='standby_certificate='+q(sc)+'\nstandby_private_key='+q(sk)+'\n'
        config.write_text(fixed+extra+policy+'[sites.deploy]\nmarker='+q(marker)+'\ngeneration_memory_mib=512\ngeneration_pids_max=64\n');config.chmod(0o600)
    def run(*args):
        return subprocess.run([str(MASTER),'tls-failover',str(config),'a.test',*args],capture_output=True,text=True,timeout=45)
    write(margin=75)
    healthy=run('--apply')
    assert healthy.returncode==0 and 'action=keep-primary' in healthy.stdout,(healthy.stdout,healthy.stderr)
    assert marker.read_text().strip()==rev.name
    write()
    plan=run('--plan')
    assert plan.returncode==0 and 'action=activate-standby' in plan.stdout,(plan.stdout,plan.stderr)
    assert marker.read_text().strip()==rev.name
    assert not list(d.glob('tls-failover-*.toml'))
    # Incorrect hostname/key and unavailable standby must not publish.
    for sc,sk in [(wrong,wrong_key),(standby,wrong_key),(None,None)]:
        write(sc=sc,sk=sk)
        bad=run('--apply')
        assert bad.returncode!=0,(bad.stdout,bad.stderr)
        assert marker.read_text().strip()==rev.name
    write(extra='acme_email="admin@example.com"\n')
    assert run('--plan').returncode!=0
    write()
    switched=run('--apply')
    assert switched.returncode==0 and 'SAKER_TLS_FAILOVER_PUBLICATION_REQUESTED' in switched.stdout,(switched.stdout,switched.stderr)
    new=marker.read_text().strip()
    assert new!=rev.name and last.read_text().strip()==rev.name
    parsed=tomllib.loads((d/new).read_text())
    assert pathlib.Path(parsed['server']['tls']['certificate']).read_bytes()==standby.read_bytes()
    # The offline fixture simulates supervisor acceptance of the revision.
    last.write_text(new+'\n')
    write(pc=replacement,pk=replacement_key,restore=False)
    no_restore=run('--apply')
    assert no_restore.returncode==0 and 'action=keep-standby' in no_restore.stdout,(no_restore.stdout,no_restore.stderr)
    assert marker.read_text().strip()==new
    write(pc=replacement,pk=replacement_key)
    restored=run('--apply')
    assert restored.returncode==0 and 'action=restore-primary' in restored.stdout,(restored.stdout,restored.stderr)
    restored_rev=tomllib.loads((d/marker.read_text().strip()).read_text())
    assert pathlib.Path(restored_rev['server']['tls']['certificate']).read_bytes()==replacement.read_bytes()
    assert not list(base.rglob('*.acme'))
    # Normal native issuance must not replace the manually configured primary.
    ordinary=subprocess.run([str(MASTER),'tls-issue',str(config),'a.test','admin@example.com','--plan'],capture_output=True,text=True,timeout=10)
    assert ordinary.returncode!=0 and 'manual-primary' in ordinary.stderr,(ordinary.stdout,ordinary.stderr)
print('SAKER_TLS_FAILOVER_OK offline selection, protected publication, restore, invalid standby rejection')
