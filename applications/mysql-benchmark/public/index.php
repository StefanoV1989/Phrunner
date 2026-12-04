<?php
declare(strict_types=1);
require __DIR__ . '/../connection.php';
header('Content-Type: application/json');
$path=parse_url($_SERVER['REQUEST_URI'],PHP_URL_PATH);
try {
    $db=bench_db();
    switch ($path) {
        case '/health':
            $ok=(int)$db->query('SELECT 1')->fetchColumn()===1;
            break;
        case '/user':
            $stmt=$db->prepare('SELECT id,name FROM phrunner_bench_authors WHERE id=?');
            $stmt->execute([42]);
            $row=$stmt->fetch(PDO::FETCH_ASSOC);
            if ($row !== ['id'=>42,'name'=>'Author 42']) throw new RuntimeException('Unexpected user');
            echo json_encode($row, JSON_THROW_ON_ERROR);
            return;
        case '/search':
            $stmt=$db->prepare('SELECT p.id,p.title,a.name AS author FROM phrunner_bench_posts p JOIN phrunner_bench_authors a ON a.id=p.author_id WHERE p.id>=? ORDER BY p.id LIMIT 25');
            $stmt->execute([100]);
            $rows=$stmt->fetchAll(PDO::FETCH_ASSOC);
            if (count($rows)!==25 || $rows[0]['id']!==100 || $rows[24]['id']!==124) throw new RuntimeException('Unexpected search results');
            echo json_encode($rows, JSON_THROW_ON_ERROR);
            return;
        case '/crud':
            if ($_SERVER['REQUEST_METHOD']!=='POST') {http_response_code(405);echo '{"ok":false}';return;}
            $db->beginTransaction();
            $stmt=$db->prepare('INSERT INTO phrunner_bench_writes (value) VALUES (?)');
            $stmt->execute(['created']);
            $id=$db->lastInsertId();
            $stmt=$db->prepare('UPDATE phrunner_bench_writes SET value=? WHERE id=?');
            $stmt->execute(['updated',$id]);
            if ($stmt->rowCount()!==1) throw new RuntimeException('Unexpected update count');
            $stmt=$db->prepare('SELECT value FROM phrunner_bench_writes WHERE id=?');
            $stmt->execute([$id]);
            if ($stmt->fetchColumn()!=='updated') throw new RuntimeException('Unexpected row');
            $stmt->closeCursor();
            $stmt=$db->prepare('DELETE FROM phrunner_bench_writes WHERE id=?');
            $stmt->execute([$id]);
            if ($stmt->rowCount()!==1) throw new RuntimeException('Unexpected delete count');
            $db->commit();
            $ok=true;
            break;
        default:
            http_response_code(404);echo '{"ok":false}';return;
    }
    if (!$ok) throw new RuntimeException('Unexpected database result');
    echo '{"ok":true}';
} catch (Throwable $e) {
    if (isset($db) && $db->inTransaction()) {try {$db->rollBack();} catch (Throwable) {}}
    // Do not log DSN, credentials, query arguments or exception content.
    error_log('PHrunner MySQL benchmark failed: '.get_class($e));
    http_response_code(500);
    echo '{"ok":false}';
}
