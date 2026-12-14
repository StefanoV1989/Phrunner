<?php
declare(strict_types=1);

use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Route;
require_once __DIR__.'/database-author.php';

Route::get('/db/user', static function () {
    $author=FixtureDatabaseAuthor::query()->findOrFail(42);
    $row=['id'=>(int)$author->getKey(),'name'=>$author->name];
    if ($row!==['id'=>42,'name'=>'Author 42']) throw new RuntimeException('Unexpected author');
    return response()->json($row);
});
Route::get('/db/search', static function () {
    $rows=DB::table('phrunner_bench_posts as p')
        ->join('phrunner_bench_authors as a','a.id','=','p.author_id')
        ->where('p.id','>=',100)->orderBy('p.id')->limit(25)
        ->get(['p.id','p.title','a.name as author'])
        ->map(static fn($r)=>['id'=>(int)$r->id,'title'=>$r->title,'author'=>$r->author])->all();
    if (count($rows)!==25 || $rows[0]['id']!==100 || $rows[24]['id']!==124) throw new RuntimeException('Unexpected search');
    return response()->json($rows);
});
Route::post('/db/crud', static function () {
    DB::transaction(static function () {
        $id=DB::table('phrunner_bench_writes')->insertGetId(['value'=>'created']);
        if (DB::table('phrunner_bench_writes')->where('id',$id)->update(['value'=>'updated'])!==1
            || DB::table('phrunner_bench_writes')->where('id',$id)->value('value')!=='updated'
            || DB::table('phrunner_bench_writes')->where('id',$id)->delete()!==1) {
            throw new RuntimeException('Unexpected CRUD result');
        }
    });
    return response()->json(['ok'=>true]);
});
Route::post('/__db_rollback', static function () {
    $id=null;
    try {
        DB::transaction(static function () use (&$id) {
            $id=DB::table('phrunner_bench_writes')->insertGetId(['value'=>'rollback']);
            throw new DomainException('fixture rollback');
        });
    } catch (DomainException $e) {
        if ($e->getMessage()!=='fixture rollback') throw $e;
    }
    if ($id===null || DB::transactionLevel()!==0
        || DB::table('phrunner_bench_writes')->where('id',$id)->exists()) {
        throw new RuntimeException('Rollback failed');
    }
    return response()->json(['rollback'=>true,'boot'=>app('fixture.boot'),'autoload'=>app('fixture.autoload')]);
});

// Pooled-only gate: intentionally leave SQL session state behind. The next
// logical PDO lease must have baseline state even when the same worker wins.
Route::post('/__db_pool_isolation', static function () {
    // Warm cleanup disconnects the Laravel Connection's PDO between requests.
    // Use the normal Connection execution path to reconnect, and force the
    // write connection for both statements so the canary tests one lease.
    $db=DB::connection();
    if ($db->getDriverName()==='pgsql') {
        $row=$db->selectOne("SELECT current_setting('application_name') AS marker, current_database() AS db, CASE WHEN to_regclass('pg_temp.saker_pool_canary') IS NULL AND NOT EXISTS(SELECT 1 FROM pg_prepared_statements WHERE name='saker_pool_probe') AND NOT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND pid=pg_backend_pid()) AND NOT EXISTS(SELECT 1 FROM pg_listening_channels()) THEN 1 ELSE 0 END AS clean", [], false);
        if ($row===null || $row->marker!=='' || $row->db!=='phrunner_ci' || (int)$row->clean!==1 || $db->transactionLevel()!==0 || $db->getPdo()->inTransaction()) {
            throw new RuntimeException('Dirty PostgreSQL pooled session');
        }
        foreach (["SET application_name='synthetic'","CREATE TEMP TABLE saker_pool_canary(v int)","PREPARE saker_pool_probe AS SELECT 1","SELECT pg_advisory_lock(941338)","LISTEN saker_pool_channel"] as $sql) {
            if (!$db->statement($sql)) throw new RuntimeException('PostgreSQL session canary failed');
        }
        return response()->json(['clean'=>true,'boot'=>app('fixture.boot'),'autoload'=>app('fixture.autoload')]);
    }
    $row=$db->selectOne("SELECT @saker_pool_canary AS marker, @@autocommit AS ac, DATABASE() AS db", [], false);
    if ($row===null || $row->marker!==null || (int)$row->ac!==1 || $row->db!=='phrunner_ci') {
        throw new RuntimeException('Dirty pooled session');
    }
    if (!$db->statement("SET @saker_pool_canary = 'synthetic'")) {
        throw new RuntimeException('Failed to seed pooled session canary');
    }
    return response()->json(['clean'=>true,'boot'=>app('fixture.boot'),'autoload'=>app('fixture.autoload')]);
});

// A minimal prepared SELECT on a normal Laravel connection. Compared with
// real CRUD this isolates much of the per-logical-connection fixed cost.
Route::get('/db/connect', static function () {
    $row=DB::connection()->selectOne('SELECT 1 AS ok', [], false);
    if ((int)$row->ok!==1) throw new RuntimeException('Unexpected connection probe');
    return response()->json(['ok'=>true]);
});

// Diagnostic only: identical response and SQL, same Laravel connection and
// cleanup. Isolate Eloquent/query-builder overhead from PDO/connector work.
Route::get('/db/user-raw', static function () {
    $pdo=DB::connection()->getPdo();
    $stmt=$pdo->prepare('SELECT id,name FROM phrunner_bench_authors WHERE id=?');
    $stmt->execute([42]);$row=$stmt->fetch(PDO::FETCH_ASSOC);
    if ($row!==['id'=>42,'name'=>'Author 42']) throw new RuntimeException('Unexpected raw author');
    return response()->json($row);
});
Route::get('/db/search-raw', static function () {
    $pdo=DB::connection()->getPdo();
    $stmt=$pdo->prepare('SELECT p.id,p.title,a.name AS author FROM phrunner_bench_posts p JOIN phrunner_bench_authors a ON a.id=p.author_id WHERE p.id>=? ORDER BY p.id LIMIT 25');
    $stmt->execute([100]);$rows=$stmt->fetchAll(PDO::FETCH_ASSOC);
    if (count($rows)!==25 || $rows[0]['id']!==100 || $rows[24]['id']!==124) throw new RuntimeException('Unexpected raw search');
    return response()->json($rows);
});
Route::get('/__db_connector_baseline', static function () {
    $row=DB::connection()->selectOne("SELECT DATABASE() AS db, @@autocommit AS ac, @@character_set_connection AS cs, @@collation_connection AS col, @@sql_mode AS mode",[],false);
    $expected=['ONLY_FULL_GROUP_BY','STRICT_TRANS_TABLES','NO_ZERO_IN_DATE','NO_ZERO_DATE','ERROR_FOR_DIVISION_BY_ZERO','NO_ENGINE_SUBSTITUTION'];
    $actual=explode(',',$row->mode);sort($actual);sort($expected);
    if ($row->db!=='phrunner_ci'||(int)$row->ac!==1||$row->cs!=='utf8mb4'||$row->col!=='utf8mb4_unicode_ci'||$actual!==$expected) throw new RuntimeException('Connector baseline mismatch');
    return response()->json(['clean'=>true,'boot'=>app('fixture.boot'),'autoload'=>app('fixture.autoload')]);
});
