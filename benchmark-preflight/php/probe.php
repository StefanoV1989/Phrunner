<?php
// Disposable loopback diagnostic only.
$path=parse_url($_SERVER['REQUEST_URI'],PHP_URL_PATH);
header('Content-Type: application/json');
if ($path==='/__raw' || $path==='/__raw_flush') {echo '{"ok":true}';if ($path==='/__raw_flush') flush();return;}
if ($path==='/__pdo') {
    $pdo=new PDO('mysql:host=127.0.0.1;port=13306;dbname=bench;charset=utf8mb4','bench','bench-ci-only',[
        PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_EMULATE_PREPARES=>false,
        PDO::ATTR_PERSISTENT=>false,
        Pdo\Mysql::ATTR_INIT_COMMAND=>'SET NAMES utf8mb4 COLLATE utf8mb4_general_ci'
    ]);
    $q=$pdo->prepare('SELECT id FROM users WHERE id=?');
    $q->execute([1]);
    if ((int)$q->fetchColumn()!==1) {http_response_code(500);return;}
    echo '{"ok":true}';return;
}
if ($path==='/__opcache') {
    $s=function_exists('opcache_get_status')?opcache_get_status(false):false;
    echo json_encode([
        'php'=>PHP_VERSION,'sapi'=>PHP_SAPI,'zts'=>PHP_ZTS,
        'enabled'=>(bool)($s['opcache_enabled']??false),
        'settings'=>array_map('ini_get',['opcache.enable','opcache.validate_timestamps','opcache.revalidate_freq','opcache.memory_consumption','opcache.max_accelerated_files']),
        'statistics'=>$s['opcache_statistics']??null,
        'memory'=>$s['memory_usage']??null,
        'cache_full'=>$s['cache_full']??null,
        'routes'=>array_map(fn($f)=>['bytes'=>filesize($f),'cached'=>function_exists('opcache_is_script_cached')&&opcache_is_script_cached($f)],glob(__DIR__.'/bootstrap/cache/routes-*.php')),
        'config_cached'=>function_exists('opcache_is_script_cached')&&opcache_is_script_cached(__DIR__.'/bootstrap/cache/config.php'),
        'autoload_cached'=>function_exists('opcache_is_script_cached')&&opcache_is_script_cached(__DIR__.'/vendor/autoload.php')
    ],JSON_THROW_ON_ERROR);return;
}
if (in_array($path,['/__phases','/__buffered','/__flushed'],true)) {
    $_SERVER['REQUEST_URI']='/ping';
    $_SERVER['QUERY_STRING']='';
    define('LARAVEL_START',microtime(true));
    $a=hrtime(true);
    require __DIR__.'/vendor/autoload.php';
    $b=hrtime(true);
    $app=require __DIR__.'/bootstrap/app.php';
    $c=hrtime(true);
    $kernel=$app->make(Illuminate\Contracts\Http\Kernel::class);
    $d=hrtime(true);
    $request=Illuminate\Http\Request::capture();
    $response=$kernel->handle($request);
    $e=hrtime(true);
    if ($path!=='/__phases') {
        $response->send($path==='/__flushed');
        $kernel->terminate($request,$response);
        return;
    }
    $kernel->terminate($request,$response);
    $f=hrtime(true);
    if ($response->getStatusCode()!==200||$response->getContent()!=='{"ok":true}') {http_response_code(500);return;}
    echo json_encode(['autoload_us'=>($b-$a)/1000,'application_us'=>($c-$b)/1000,'kernel_resolve_us'=>($d-$c)/1000,'handle_us'=>($e-$d)/1000,'terminate_us'=>($f-$e)/1000,'total_us'=>($f-$a)/1000],JSON_THROW_ON_ERROR);return;
}
http_response_code(404);
