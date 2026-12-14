#!/usr/bin/env python3
"""Plain PDO, same SQL handlers for classic and native HTTP callback lifecycles."""
import json,pathlib,shutil,sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
app=pathlib.Path(sys.argv[1])
pg='--postgres' in sys.argv[3:]
shutil.copytree(ROOT/'applications/mysql-benchmark',app)
shutil.copyfile(ROOT/'compat/phrunner.php',app/'compat.php')
# Move dispatch outside the public root; load its declarations once via bootstrap.
source=(app/'public/index.php').read_text()
assert source.count("require __DIR__ . '/../connection.php';")==1
source=source.replace("require __DIR__ . '/../connection.php';","")
(app/'dispatch.php').write_text(source)
(app/'.phrunner-generation').write_text('fixture')
(app/'public/index.php').write_text(r'''<?php
declare(strict_types=1);
require_once dirname(__DIR__).'/compat.php';
$stable=phrunner_run_once(static function ():array {
    require_once dirname(__DIR__).'/connection.php';
    return ['boot'=>bin2hex(random_bytes(8)), 'autoload'=>bin2hex(random_bytes(8))];
});
phrunner_on_request(static function () use ($stable):void {
    header('Content-Type: application/json');
    header('X-Saker-Fixture-Boot: '.$stable['boot']);
    header('X-Saker-Fixture-Autoload: '.$stable['autoload']);
    $path=parse_url($_SERVER['REQUEST_URI'],PHP_URL_PATH);
    if ($path==='/__state') {
        echo json_encode(['identity'=>$_SERVER['HTTP_X_FIXTURE_IDENTITY']??null,'cookie'=>$_COOKIE['fixture']??null],JSON_THROW_ON_ERROR);
        return;
    }
    if ($path==='/__jit') {
        $s=opcache_get_status(false);
        echo json_encode(['opcache'=>is_array($s)&&($s['opcache_enabled']??false),'jit'=>is_array($s)?($s['jit']??null):null],JSON_THROW_ON_ERROR);
        return;
    }
    if ($path==='/__db_physical') {
        $db=bench_db();
        $sql=$db->getAttribute(PDO::ATTR_DRIVER_NAME)==='pgsql'?'SELECT pg_backend_pid()':'SELECT CONNECTION_ID()';
        $id=(int)$db->query($sql)->fetchColumn();
        if ($id<=0 || $db->inTransaction()) throw new RuntimeException('Invalid physical connection probe');
        header('X-Saker-Fixture-Backend: '.(string)$id);
        echo '{"ok":true}';
        return;
    }
    if ($path==='/__db_pool_isolation') {
        $db=bench_db();
        if ($db->getAttribute(PDO::ATTR_DRIVER_NAME)==='pgsql') {
            $row=$db->query("SELECT current_setting('application_name') AS marker, current_database() AS db, to_regclass('pg_temp.saker_pool_canary') IS NULL AS temp_clean, NOT EXISTS(SELECT 1 FROM pg_prepared_statements WHERE name='saker_pool_probe') AS prepared_clean, NOT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND pid=pg_backend_pid()) AS locks_clean, NOT EXISTS(SELECT 1 FROM pg_listening_channels()) AS listen_clean")->fetch(PDO::FETCH_ASSOC);
            if ($row['marker']!=='' || $row['db']!=='phrunner_ci' || $db->inTransaction()
                || $row['temp_clean']!==true || $row['prepared_clean']!==true || $row['locks_clean']!==true || $row['listen_clean']!==true) throw new RuntimeException('Dirty PostgreSQL pooled session');
            $db->exec("SET application_name='synthetic'; CREATE TEMP TABLE saker_pool_canary(v int); PREPARE saker_pool_probe AS SELECT 1; SELECT pg_advisory_lock(941338); LISTEN saker_pool_channel");
        } else {
            $row=$db->query("SELECT @saker_pool_canary AS marker, @@autocommit AS ac, DATABASE() AS db")->fetch(PDO::FETCH_ASSOC);
            if ($row['marker']!==null || (int)$row['ac']!==1 || $row['db']!=='phrunner_ci') throw new RuntimeException('Dirty pooled session');
            $db->exec("SET @saker_pool_canary = 'synthetic'");
        }
        echo '{"clean":true}';
        return;
    }
    if ($path==='/__db_rollback') {
        $db=bench_db();
        $db->beginTransaction();
        if ($db->getAttribute(PDO::ATTR_DRIVER_NAME)==='pgsql') {
            $insert=$db->query("INSERT INTO phrunner_bench_writes (value) VALUES ('rollback') RETURNING id");
            $id=$insert->fetchColumn();
            $insert->closeCursor();
        } else {
            $db->exec("INSERT INTO phrunner_bench_writes (value) VALUES ('rollback')");
            $id=$db->lastInsertId();
        }
        $db->rollBack();
        $q=$db->prepare('SELECT COUNT(*) FROM phrunner_bench_writes WHERE id=?');
        $q->execute([$id]);
        if ((int)$q->fetchColumn()!==0 || $db->inTransaction()) throw new RuntimeException('Rollback failed');
        echo '{"rollback":true}';
        return;
    }
    require dirname(__DIR__).'/dispatch.php';
},native_http:true);
''')
probes=[]
for identity in ('alpha',None,'beta',None):
    probes.append(dict(path='/__state',headers={'X-Fixture-Identity':identity,'Cookie':'fixture='+identity} if identity else {},expected_json=dict(identity=identity,cookie=identity)))
probes.append(dict(path='/__db_rollback',method='POST',expected_json=dict(rollback=True)))
compact=lambda v:json.dumps(v,separators=(',',':'))
pwd='phrunner-ci-test-only'
suite=dict(plain_php=True,callback=True,callback_modes=['warm'],probes=probes,
    pool_probes=[dict(path='/__db_pool_isolation',method='POST',expected_json=dict(clean=True)) for _ in range(4)],
    header_markers=dict(boot='X-Saker-Fixture-Boot',autoload='X-Saker-Fixture-Autoload'),
    environment=dict(PHRUNNER_BENCH_DSN='mysql:host=127.0.0.1;port=13306;dbname=phrunner_ci;charset=utf8mb4',PHRUNNER_BENCH_USER='phrunner_ci',PHRUNNER_BENCH_PASSWORD=pwd,PHRUNNER_BENCH_PERSISTENT='0'),
    warm_env={},local_env={},
    pool=dict(PHRUNNER_NATIVE_MYSQL='1',PHRUNNER_NATIVE_BATCH_RESET='1',PHRUNNER_PROXY_UPSTREAM='127.0.0.1:13306',PHRUNNER_PROXY_USER='phrunner_ci',PHRUNNER_PROXY_DB='phrunner_ci',PHRUNNER_PROXY_PASSWORD=pwd,PHRUNNER_PROXY_UPSTREAM_PASSWORD=pwd,PHRUNNER_PROXY_MAX='16',PHRUNNER_PROXY_PROFILE='1'),
    pool_variants={'saker-classic-poll-pool':dict(PHRUNNER_NATIVE_MYSQL_POLL_READ='1'),'saker-callback-warm-poll-pool':dict(PHRUNNER_NATIVE_MYSQL_POLL_READ='1')},
    db_diagnostics=dict(container='saker-fixture-mysql',command=['docker','exec','saker-fixture-mysql','mysql','-N','-B','-uroot','-pphrunner-ci-root-only']),
    db_check=dict(command=['docker','exec','saker-fixture-mysql','mysql','-N','-B','-uphrunner_ci','-p'+pwd,'phrunner_ci','-e','SELECT COUNT(*) FROM phrunner_bench_writes'],expected='0'),
    workloads=[dict(name='db-connect',path='/health',expected='{"ok":true}'),
        dict(name='db-user',path='/user',expected=compact(dict(id=42,name='Author 42'))),
        dict(name='db-search',path='/search',expected=compact([dict(id=i,title='Post '+str(i),author='Author '+str((i-1)%100+1)) for i in range(100,125)])),
        dict(name='db-crud',path='/crud',method='POST',expected='{"ok":true}')])
if '--mysql-handle-pool' in sys.argv[3:]:
    assert not pg
    suite['pool_variants']['saker-callback-warm-handle-pool']=dict(
        PHRUNNER_NATIVE_MYSQL='0',SAKER_MYSQL_HANDLE_POOL='1',SAKER_MYSQL_HANDLE_HOST='127.0.0.1',
        SAKER_MYSQL_HANDLE_PORT='13306',SAKER_MYSQL_HANDLE_USER='phrunner_ci',SAKER_MYSQL_HANDLE_DB='phrunner_ci',
        SAKER_MYSQL_HANDLE_PASSWORD=pwd,SAKER_MYSQL_HANDLE_MAX='16')
    if '--mysql-handle-final' in sys.argv[3:]:
        base=suite['pool_variants']['saker-callback-warm-handle-pool']
        suite['pool_variants']['saker-callback-warm-handle-reset-pool']=dict(base,SAKER_MYSQL_HANDLE_RESET='command')
        suite['pool_variants']['saker-callback-warm-handle-local-pool']=dict(base,SAKER_MYSQL_HANDLE_RESET='command',SAKER_MYSQL_HANDLE_HEALTH='local')
if '--mysql-sync-reset' in sys.argv[3:]:
    assert not pg
    suite['pool_variants']['saker-callback-warm-poll-sync-pool']=dict(PHRUNNER_NATIVE_MYSQL_POLL_READ='1',PHRUNNER_NATIVE_MYSQL_SYNC_RESET='1')
if pg:
    suite['database_engine']='postgres'
    suite['environment']['PHRUNNER_BENCH_DSN']='pgsql:host=127.0.0.1;port=15432;dbname=phrunner_ci;sslmode=disable'
    suite['pool']=dict(PHRUNNER_PG_POOL_DSN='host=127.0.0.1 port=15432 dbname=phrunner_ci user=phrunner_ci password='+pwd+' sslmode=disable connect_timeout=5',
        PHRUNNER_PG_POOL_SIZE='16',PHRUNNER_NATIVE_PG_KEEPALIVE_SECONDS='30')
    suite.pop('pool_variants')
    suite.pop('db_diagnostics')
    suite['db_check']=dict(command=['docker','exec','-e','PGPASSWORD='+pwd,'saker-fixture-postgres','psql','-w','-h','127.0.0.1','-p','15432','-U','phrunner_ci','-d','phrunner_ci','-Atc','SELECT COUNT(*) FROM phrunner_bench_writes'],expected='0')
if '--compare-engines' in sys.argv[3:]:
    # Stock PDO persistence is a clean-workload diagnostic, not proof of
    # arbitrary SQL session isolation. Native pool keeps all dirty canaries.
    suite['mode_variants']={'saker-callback-warm-pdo-persistent':dict(PHRUNNER_BENCH_PERSISTENT='1')}
    suite['stock_pdo_modes']=['saker-callback-warm-pdo-persistent']
    suite['stock_pdo_probes']=[dict(path='/__db_physical',expected='{"ok":true}') for _ in range(4)]
    suite['header_markers']['backend']='X-Saker-Fixture-Backend'
    if pg:
        suite['pg_diagnostics']=dict(container='saker-fixture-postgres',command=['docker','exec','-e','PGPASSWORD='+pwd,'saker-fixture-postgres','psql','-w','-h','127.0.0.1','-p','15432','-U','phrunner_ci','-d','phrunner_ci','-Atc'])
pathlib.Path(sys.argv[2]).write_text(json.dumps(suite,indent=2))
