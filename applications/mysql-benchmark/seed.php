<?php
declare(strict_types=1);
require __DIR__ . '/connection.php';

// Destructive operations limited to explicitly named disposable tables.
if (getenv('PHRUNNER_BENCH_SEED') !== 'disposable-only') {
    throw new RuntimeException('Explicit disposable-only seed opt-in required');
}
$db = bench_db();
$db->exec('DROP TABLE IF EXISTS phrunner_bench_writes');
$db->exec('DROP TABLE IF EXISTS phrunner_bench_posts');
$db->exec('DROP TABLE IF EXISTS phrunner_bench_authors');
$db->exec('CREATE TABLE phrunner_bench_authors (id INT PRIMARY KEY, name VARCHAR(80) NOT NULL) ENGINE=InnoDB');
$db->exec('CREATE TABLE phrunner_bench_posts (id INT PRIMARY KEY, author_id INT NOT NULL, title VARCHAR(100) NOT NULL, body VARCHAR(200) NOT NULL, INDEX(author_id), FOREIGN KEY(author_id) REFERENCES phrunner_bench_authors(id)) ENGINE=InnoDB');
$db->exec('CREATE TABLE phrunner_bench_writes (id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, value VARCHAR(80) NOT NULL) ENGINE=InnoDB');
$db->beginTransaction();
$author=$db->prepare('INSERT INTO phrunner_bench_authors VALUES (?,?)');
for ($i=1;$i<=100;$i++) $author->execute([$i,'Author '.$i]);
$post=$db->prepare('INSERT INTO phrunner_bench_posts VALUES (?,?,?,?)');
for ($i=1;$i<=10000;$i++) $post->execute([$i,($i-1)%100+1,'Post '.$i,'Body '.$i]);
$db->commit();
echo "Seeded 100 authors and 10000 posts\n";
