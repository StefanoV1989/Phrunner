#!/usr/bin/env python3
"""Real stock WordPress fixture, isolated disposable CI database; never production."""
import hashlib,json,os,pathlib,subprocess as sp,sys,time
root,php,out=map(lambda x:pathlib.Path(x).resolve(),sys.argv[1:])
assert os.environ.get('GITHUB_ACTIONS')=='true'
root.mkdir(parents=True,exist_ok=True);out.mkdir(parents=True,exist_ok=True)
archive=root.parent/'wordpress-7.2.tar.gz'
sp.run(['curl','-fSL','--retry','3','https://wordpress.org/wordpress-7.2.tar.gz','-o',str(archive)],check=True)
(out/'wordpress-sha256.txt').write_text(hashlib.sha256(archive.read_bytes()).hexdigest()+'\n')
sp.run(['tar','-xzf',str(archive),'--strip-components=1','-C',str(root)],check=True)
# No edits to any shipped WordPress core file.
(root/'wp-config.php').write_text("""<?php
define('DB_NAME','wordpress');
define('DB_USER','wordpress');
define('DB_PASSWORD','tensekai-ci-fixture-only');
define('DB_HOST','127.0.0.1:13306');
define('DB_CHARSET','utf8mb4');
define('DB_COLLATE','');
define('WP_HOME','http://127.0.0.1:18080');
define('WP_SITEURL',WP_HOME);
define('DISABLE_WP_CRON',true);
define('AUTOMATIC_UPDATER_DISABLED',true);
define('WP_HTTP_BLOCK_EXTERNAL',true);
define('WP_DEBUG',false);
define('AUTH_KEY','ci-only-auth-key');
define('SECURE_AUTH_KEY','ci-only-secure-auth-key');
define('LOGGED_IN_KEY','ci-only-logged-in-key');
define('NONCE_KEY','ci-only-nonce-key');
define('AUTH_SALT','ci-only-auth-salt');
define('SECURE_AUTH_SALT','ci-only-secure-auth-salt');
define('LOGGED_IN_SALT','ci-only-logged-in-salt');
define('NONCE_SALT','ci-only-nonce-salt');
$table_prefix='wp_';
define('ABSPATH',__DIR__.'/');
require_once ABSPATH.'wp-settings.php';
""")
name='tensekai-wp-ci-db'
sp.run(['docker','rm','-f',name],capture_output=True)
sp.run(['docker','run','-d','--name',name,'--network','host','--memory=2g','-e','MYSQL_ROOT_PASSWORD=tensekai-ci-root-only','-e','MYSQL_DATABASE=wordpress','-e','MYSQL_USER=wordpress','-e','MYSQL_PASSWORD=tensekai-ci-fixture-only','mysql:8.4','--bind-address=127.0.0.1','--port=13306','--mysqlx=OFF'],check=True)
for _ in range(90):
    q=sp.run(['docker','exec',name,'mysql','-h127.0.0.1','-P13306','-uwordpress','-ptensekai-ci-fixture-only','wordpress','-e','SELECT 1'],capture_output=True)
    if q.returncode==0:break
    time.sleep(1)
else:raise RuntimeError('MySQL not ready')
seed=root.parent/'seed-wp.php'
seed.write_text("""<?php
define('WP_INSTALLING',true);
$_SERVER['HTTP_HOST']='127.0.0.1:18080';
$_SERVER['REQUEST_URI']='/';
$_SERVER['REQUEST_METHOD']='GET';
require $argv[1].'/wp-load.php';
require_once ABSPATH.'wp-admin/includes/upgrade.php';
add_filter('pre_wp_mail',static fn()=>true);
wp_install('Tensekai Fixture','fixtureadmin','fixture@example.invalid',false,'','fixture-password-ci-only');
if(!get_user_by('login','fixtureadmin'))throw new RuntimeException('Admin not created');
$user=wp_insert_user(['user_login'=>'fixture_reader','user_pass'=>'fixture-reader-ci-only','user_email'=>'reader@example.invalid','role'=>'subscriber']);
if(is_wp_error($user))throw new RuntimeException('Subscriber not created');
for($i=0;$i<3;$i++){
    $id=wp_insert_post(['post_title'=>'TensekaiFixture '.$i,'post_content'=>'Fixture content','post_status'=>'publish','post_type'=>'post'],true);
    if(is_wp_error($id)||!$id)throw new RuntimeException('Seed failed');
}
global $wpdb;
if($wpdb->query('CREATE TABLE tensekai_wp_probe (token VARCHAR(80) PRIMARY KEY) ENGINE=InnoDB')===false)throw new RuntimeException('Probe table failed');
$admin=get_user_by('login','fixtureadmin')->ID;
$rows=[];
foreach([$admin,$user] as $uid)$rows[]=['id'=>$uid,'cookie'=>LOGGED_IN_COOKIE.'='.rawurlencode(wp_generate_auth_cookie($uid,time()+3600,'logged_in'))];
file_put_contents($argv[2],json_encode($rows,JSON_THROW_ON_ERROR));
echo 'WP_SEED_OK';
""")
# Cookie file is outside the uploaded artifact and never printed.
cookie=root.parent/'wp-fixture-cookies.json'
try:
    res=sp.run([str(php),'-n',str(seed),str(root),str(cookie)],check=True,capture_output=True,text=True,timeout=90)
    assert 'WP_SEED_OK' in res.stdout,res.stderr
finally:seed.unlink(missing_ok=True)
cookie.chmod(0o600)
(out/'db-version.txt').write_text(sp.check_output(['docker','exec',name,'mysql','-N','-uroot','-ptensekai-ci-root-only','-e','SELECT VERSION(),@@innodb_flush_log_at_trx_commit,@@sync_binlog'],text=True))
print('TENSEKAI_WP_FIXTURE_READY',flush=True)
