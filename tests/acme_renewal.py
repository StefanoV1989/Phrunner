#!/usr/bin/env python3
"""Offline native renewal scheduling: explicit opt-in, skip, isolation and failure."""
import os,pathlib,subprocess,tempfile,json
ROOT=pathlib.Path(__file__).resolve().parents[1]
MASTER=ROOT/'target/master/release/phrunner-master'
assert os.geteuid()==0
with tempfile.TemporaryDirectory(prefix='saker-renew-',dir='/var/lib') as td:
    base=pathlib.Path(td);base.chmod(0o755)
    cert=base/'long.pem';key=base/'long.key'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','90','-subj','/CN=b.test','-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
    key.chmod(0o600);cert.chmod(0o644)
    text='listen="0.0.0.0:443"\nhttp_listen="0.0.0.0:80"\ntls=true\npublic_tls=true\nisolate_users=true\n'
    for host,opted in [('a.test',True),('b.test',True),('c.test',False)]:
        d=base/host;d.mkdir(mode=0o755)
        webroot=d/'acme';(webroot/'.well-known/acme-challenge').mkdir(parents=True)
        rev=d/'site.toml';rev.write_text('[server]\nlisten="0.0.0.0:443"\nhosts=["'+host+'"]\n[server.tls]\ncertificate='+json.dumps(str(cert))+'\nprivate_key='+json.dumps(str(key))+'\n');rev.chmod(0o640)
        marker=d/'deploy.marker';state=d/'.deploy.marker.last-good'
        for f in (marker,state):f.write_text(rev.name+'\n');f.chmod(0o600)
        text+='[[sites]]\nhosts=["'+host+'"]\ntransport="https"\nruntime_id="php85"\nconfig='+json.dumps(str(rev))+'\nacme_webroot='+json.dumps(str(webroot))+'\n'
        if opted:text+='acme_email="admin@example.com"\n'
        text+='[sites.deploy]\nmarker='+json.dumps(str(marker))+'\ngeneration_memory_mib=512\ngeneration_pids_max=64\n'
    cfg=base/'master.toml';cfg.write_text(text);cfg.chmod(0o600)
    def run(*args,config=cfg):
        return subprocess.run([str(MASTER),'tls-renew-all',str(config),*args],capture_output=True,text=True,timeout=20)
    before={p:p.read_bytes() for p in base.glob('*/deploy.marker')}
    plan=run('--plan')
    assert plan.returncode==0,(plan.stdout,plan.stderr)
    assert 'enrolled=2 failed=0 plan=true' in plan.stdout and 'host=c.test' not in plan.stdout
    assert not list(base.rglob('.saker-acme.lock')) and not list(base.rglob('*.acme'))
    # First site has a rejected/pending marker. Other opted-in site still
    # gets its real openssl expiration check. No CA network is needed.
    bad=base/'a.test/deploy.marker';bad.write_text('missing.toml\n')
    result=run()
    assert result.returncode!=0,(result.stdout,result.stderr)
    assert 'SAKER_ACME_RENEW_SITE_FAILED host=a.test' in result.stderr
    assert 'SAKER_ACME_RENEWAL_NOT_DUE host=b.test' in result.stdout
    assert 'enrolled=2 failed=1 plan=false' in result.stdout
    assert 'host=c.test' not in result.stdout
    assert (base/'b.test/deploy.marker').read_bytes()==before[base/'b.test/deploy.marker']
    bad.write_bytes(before[bad])
    result=run()
    assert result.returncode==0,(result.stdout,result.stderr)
    assert 'SAKER_ACME_RENEWAL_NOT_DUE host=a.test' in result.stdout and 'SAKER_ACME_RENEWAL_NOT_DUE host=b.test' in result.stdout
    assert 'enrolled=2 failed=0 plan=false' in result.stdout
    assert not (base/'c.test/acme/.well-known/acme-challenge/.saker-acme.lock').exists()
    assert not list(base.rglob('*.acme'))
    assert all(p.read_bytes()==v for p,v in before.items())
    # Global opt-out vetoes site opt-in, without touching active revisions.
    disabled=base/'disabled.toml';disabled.write_text('acme_renewal={enabled=false}\n'+text.replace('acme_email="admin@example.com"','acme_email="admin@example.com"\nacme_renewal={enabled=true}'));disabled.chmod(0o600)
    off=run(config=disabled);assert off.returncode==0 and 'enrolled=0 failed=0 plan=false' in off.stdout,(off.stdout,off.stderr)
    per=base/'per-site.toml';per.write_text('acme_renewal={strategy="percent",percent=75}\n'+text.replace('acme_email="admin@example.com"','acme_email="admin@example.com"\nacme_renewal={enabled=false,percent=70}',1));per.chmod(0o600)
    selected=run(config=per);assert selected.returncode==0 and 'enrolled=1 failed=0 plan=false' in selected.stdout and 'SAKER_ACME_RENEWAL_NOT_DUE host=b.test' in selected.stdout,(selected.stdout,selected.stderr)
    assert 'source=percent' in selected.stdout
    for i,invalid in enumerate(['acme_renewal={percent=99}\n'+text,text.replace('admin@example.com','--bad',1),text.replace('hosts=["b.test"]','hosts=["a.test"]'),text.replace('transport="https"','transport="http"',1)]):
        other=base/f'invalid{i}.toml';other.write_text(invalid);other.chmod(0o600)
        rejected=run('--plan',config=other);assert rejected.returncode!=0,(rejected.stdout,rejected.stderr)
        assert 'SAKER_ACME_RENEW_SITE host=' not in rejected.stdout
    assert run('--unknown').returncode!=0
    cfg.chmod(0o644);assert run('--plan').returncode!=0
print('SAKER_ACME_RENEWAL_OK opt-in, offline plan, due check, failure isolation, unchanged revisions')
