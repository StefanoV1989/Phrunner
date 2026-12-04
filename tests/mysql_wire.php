<?php
declare(strict_types=1);
function connect(?string $password=null): PDO {
    return new PDO(getenv('PHRUNNER_BENCH_DSN'),getenv('PHRUNNER_BENCH_USER'),$password ?? getenv('PHRUNNER_BENCH_PASSWORD'),[
        PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_EMULATE_PREPARES=>false,PDO::ATTR_PERSISTENT=>false,
    ]);
}
function check(bool $condition,string $message): void {if (!$condition) throw new RuntimeException($message);}
try {connect('wrong-password');throw new RuntimeException('wrong credentials accepted');} catch(PDOException $e) {check((int)($e->errorInfo[1] ?? 0)===1045,'wrong password must produce access denied');}
$a=connect();
$id=(int)$a->query('SELECT CONNECTION_ID()')->fetchColumn();
$a->exec('DROP TABLE IF EXISTS phrunner_wire_test');
$a->exec('CREATE TABLE phrunner_wire_test (id INT PRIMARY KEY, payload VARBINARY(128)) ENGINE=InnoDB');
$a->exec("SET @phrunner_wire_secret='private-token'");
$a->exec('CREATE TEMPORARY TABLE phrunner_wire_temp (id INT)');
$a->beginTransaction();
$st=$a->prepare('INSERT INTO phrunner_wire_test VALUES (?,?)');
$st->execute([1,"binary\0data"]);$st=null;$a=null;
$b=connect();
// The compatibility test starts a one-slot proxy, forcing physical reuse.
check((int)$b->query('SELECT CONNECTION_ID()')->fetchColumn()===$id,'backend socket was not reused');
check($b->query('SELECT @phrunner_wire_secret')->fetchColumn()===null,'session variable leaked');
check((int)$b->query('SELECT COUNT(*) FROM phrunner_wire_test')->fetchColumn()===0,'abandoned transaction leaked');
try {$b->query('SELECT * FROM phrunner_wire_temp');throw new RuntimeException('temporary table leaked');}catch(PDOException $e){check($e->getCode()==='42S02','unexpected missing table SQLSTATE');}
$b->beginTransaction();
$st=$b->prepare('INSERT INTO phrunner_wire_test VALUES (?,?)');$st->execute([2,"binary\0data"]);$st=null;
$b->exec('SAVEPOINT sp');$b->exec("UPDATE phrunner_wire_test SET payload='wrong' WHERE id=2");$b->exec('ROLLBACK TO SAVEPOINT sp');$b->commit();
$st=$b->prepare('WITH items AS (SELECT id,payload FROM phrunner_wire_test) SELECT payload FROM items WHERE id=?');$st->execute([2]);check($st->fetchColumn()==="binary\0data",'binary native prepare/CTE mismatch');$st=null;
try {$b->exec("INSERT INTO phrunner_wire_test VALUES (2,'duplicate')");throw new RuntimeException('duplicate key accepted');}catch(PDOException $e){check($e->getCode()==='23000','SQLSTATE lost');}
$b->exec('DROP TABLE phrunner_wire_test');$b=null;
echo "MYSQL_WIRE_PDO_OK reuse rollback reset native-prepare binary CTE SQLSTATE savepoint auth\n";
