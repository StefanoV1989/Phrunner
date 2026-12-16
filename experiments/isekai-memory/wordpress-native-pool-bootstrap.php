<?php
declare(strict_types=1);
if(getenv('GITHUB_ACTIONS')!=='true'||getenv('PHRUNNER_NATIVE_MYSQL')!=='1')throw new RuntimeException('CI only');
mysqli_report(MYSQLI_REPORT_OFF);
foreach([['tensekai-ci-fixture-only',null,true],['invalid-password',null,false],['tensekai-ci-fixture-only','foreign_schema',false]] as [$password,$db,$ok]){
    $m=mysqli_init();
    $connected=@mysqli_real_connect($m,'127.0.0.1','wordpress',$password,$db,13306);
    if($connected!==$ok)throw new RuntimeException('Unexpected native scoped authentication result');
    if($ok){
        if(!$m->select_db('wordpress')||$m->query('SELECT DATABASE()')->fetch_row()[0]!=='wordpress')throw new RuntimeException('Native schema selection failed');
        $m->close();
    }
    unset($m);
}
unset($password,$db,$ok,$connected);
require __DIR__.'/wordpress.php';
