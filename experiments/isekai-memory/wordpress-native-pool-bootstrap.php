<?php
declare(strict_types=1);
if(getenv('GITHUB_ACTIONS')!=='true'||getenv('PHRUNNER_NATIVE_MYSQL')!=='1')throw new RuntimeException('CI only');
if((bool)ini_get('mysqli.allow_persistent'))throw new RuntimeException('mysqli persistent cache must be disabled');
mysqli_report(MYSQLI_REPORT_OFF);
foreach([['tensekai-ci-fixture-only',null,true],['invalid-password',null,false],['tensekai-ci-fixture-only','foreign_schema',false]] as $case=>[$password,$db,$ok]){
    $m=mysqli_init();
    $connected=@mysqli_real_connect($m,'127.0.0.1','wordpress',$password,$db,13306);
    error_log('TENSEKAI_MYSQL_PREFLIGHT case='.$case.' connected='.(int)$connected.' errno='.mysqli_connect_errno());
    if($connected!==$ok)throw new RuntimeException('Unexpected native scoped authentication result case='.$case);
    if($ok){
        if(!$m->select_db('wordpress')){error_log('TENSEKAI_MYSQL_SELECT_FAILED errno='.$m->errno);throw new RuntimeException('Native schema selection failed');}
        $result=$m->query('SELECT DATABASE()');
        if(!$result||$result->fetch_row()[0]!=='wordpress'){error_log('TENSEKAI_MYSQL_QUERY_FAILED errno='.$m->errno);throw new RuntimeException('Native schema query failed');}
        $result->free();unset($result);
        error_log('TENSEKAI_MYSQL_PREFLIGHT_SCHEMA_OK');
        $m->close();
    }
    unset($m);
}
unset($case,$password,$db,$ok,$connected);
$links=mysqli_get_links_stats();
if($links['active_plinks']!==0||$links['cached_plinks']!==0)throw new RuntimeException('Persistent mysqli cache unexpectedly active');
unset($links);
require __DIR__.'/wordpress.php';
