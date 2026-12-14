<?php
declare(strict_types=1);
require_once dirname(__DIR__).'/compat.php';
$boot=saker_run_once(static fn()=>bin2hex(random_bytes(8)));
$base=saker_run_once(static fn()=>['auth'=>null,'nested'=>['key'=>null],'routes'=>array_fill(0,64,'route')]);
saker_on_request(static function()use($boot,$base):void{
    $id=(string)($_GET['id']??'ready');
    $engine=(int)($_GET['engine']??1);
    $mode=(string)($_GET['mode']??'async');
    $n=8;$fibers=[];$waiting=[];$results=[];
    $width=match($mode){'batch'=>8,'batch2'=>4,'canary','abandon'=>1,default=>1};
    if($mode==='canary'||$mode==='abandon')$n=1;
    $auth=$_SERVER['HTTP_AUTHORIZATION']??'';$body=file_get_contents('php://input');
    // Only fixture SQL and explicit scoped values. Not a transparent PDO adapter.
    if($mode==='sync'){
        $dsn=$engine===1?'mysql:host=127.0.0.1;port=3306;dbname=isekai;charset=utf8mb4':'pgsql:host=127.0.0.1;port=5432;dbname=isekai';
        $pdo=new PDO($dsn,'isekai','isekai-ci-password',[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_PERSISTENT=>true]);
        $stmt=$pdo->prepare('SELECT val FROM isekai_probe WHERE id = ?');
        for($k=1;$k<=$n;$k++){$stmt->execute([$k]);$results[$k]=(int)$stmt->fetchColumn();$stmt->closeCursor();}
        unset($stmt,$pdo);
    }else{
        for($k=1;$k<=$n;$k+=$width){
            $f=new Fiber(static function()use($base,$id,$engine,$k,$width,$mode){
                return saker_experimental_context_run($base,static function()use($id,$engine,$k,$width,$mode){
                    $s=saker_experimental_context_read();
                    if($s['auth']!==null||$s['nested']['key']!==null||$s['routes'][17]!=='route')throw new RuntimeException('dirty baseline');
                    $s['auth']=$id.'-'.$k;$s['nested']['key']=$k;$s['routes'][17]=$s['auth'];
                    saker_experimental_context_write($s);
                    $ticket=saker_experimental_db_submit($engine,$k,$width,$mode==='canary'||$mode==='abandon');
                    if(!is_int($ticket))throw new RuntimeException('submit');
                    if(saker_experimental_db_submit($engine,$k)!==false||saker_experimental_io_cancel($ticket)!==false||saker_experimental_io_next(1)!==false)throw new RuntimeException('foreign scheduler access');
                    if($mode==='abandon')return 11; // native scope must drain the unconsumed transaction
                    $event=Fiber::suspend($ticket);
                    $v=saker_experimental_context_read();
                    if($v!==$s||$event[0]!==$ticket||$event[1]!==1||$event[2]!==array_sum(range($k,$k+$width-1))*11)throw new RuntimeException('wrong result/context');
                    return $event[2];
                });
            });
            $ticket=$f->start();
            if($mode==='abandon'){if(!$f->isTerminated()||$f->getReturn()!==11)throw new RuntimeException('abandon');$results[$k]=11;unset($f);continue;}
            if(!is_int($ticket)||isset($waiting[$ticket]))throw new RuntimeException('ticket');
            $waiting[$ticket]=$k;$fibers[$k]=$f;unset($f);
        }
        try{
            while($waiting){
                $event=saker_experimental_io_next(10000);
                if(!is_array($event)||!isset($waiting[$event[0]]))throw new RuntimeException('completion');
                $k=$waiting[$event[0]];unset($waiting[$event[0]]);
                $f=$fibers[$k];$f->resume($event);
                if(!$f->isTerminated())throw new RuntimeException('unexpected suspend');
                $results[$k]=$f->getReturn();unset($fibers[$k],$f);
            }
        }finally{
            foreach($waiting as $ticket=>$k)saker_experimental_io_cancel($ticket);
            foreach($fibers as $f){if($f->isSuspended()){try{$f->throw(new RuntimeException('cancelled'));}catch(Throwable){}}}
            unset($f);$fibers=[];
        }
        // Test rejected foreign/root access and exception cleanup with slot reuse.
        $rejected=false;try{saker_experimental_context_read();}catch(Error){$rejected=true;}
        if(!$rejected)throw new RuntimeException('root read');
        $f=new Fiber(static function()use($base){
            try{saker_experimental_context_run($base,static function(){throw new RuntimeException('expected');});}catch(RuntimeException $e){if($e->getMessage()!=='expected')throw $e;}
            return saker_experimental_context_run($base,static fn()=>saker_experimental_context_read()['auth']);
        });$f->start();if(!$f->isTerminated()||$f->getReturn()!==null)throw new RuntimeException('dirty recycle');unset($f);
    }
    if($base['auth']!==null||$base['nested']['key']!==null||$base['routes'][17]!=='route')throw new RuntimeException('base changed');
    ksort($results);
    header('Content-Type: application/json');
    echo json_encode(['id'=>$id,'auth'=>$auth,'body'=>hash('sha256',$body),'boot'=>$boot,'sum'=>array_sum($results),'results'=>array_values($results)],JSON_THROW_ON_ERROR);
},true);
