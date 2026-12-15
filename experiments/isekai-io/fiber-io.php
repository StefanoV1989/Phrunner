<?php
declare(strict_types=1);
require_once dirname(__DIR__).'/compat.php';
$boot=saker_run_once(static fn()=>bin2hex(random_bytes(8)));
$base=saker_run_once(static fn()=>['tag'=>null]);
saker_on_request(static function()use($boot,$base):void{
    $id=(string)($_GET['id']??'ready');$mode=(string)($_GET['mode']??'ready');
    $auth=$_SERVER['HTTP_AUTHORIZATION']??'';$body=file_get_contents('php://input');
    $port=(int)getenv('SAKER_FIBER_FIXTURE_PORT');
    $fibers=[];$waiting=[];$results=[];$issued=[];
    $count=32;
    try{
        for($i=0;$i<$count;$i++){
            $f=new Fiber(static function()use($base,$id,$i,$mode,$port){
                return saker_experimental_context_run($base,static function()use($id,$i,$mode,$port){
                    $tag=$id.'-'.$i;saker_experimental_context_write(['tag'=>$tag]);
                    for($round=0;$round<2;$round++){
                        $s=stream_socket_client('tcp://127.0.0.1:'.$port,$errno,$err,1);
                        if(!$s)throw new RuntimeException('socket');
                        try{
                            stream_set_blocking($s,false);
                            $kind=$mode==='mixed'?($i%4):0;
                            $ticket=saker_experimental_context_watch($s,$kind===1?10:2000);
                            if(!is_int($ticket)||saker_experimental_context_watch($s,100)!==false||saker_experimental_context_take($ticket)!==false)throw new RuntimeException('watch ownership');
                            if($kind===0){
                                $payload=$tag.'-'.$round."\n";
                                if(fwrite($s,$payload)!==strlen($payload))throw new RuntimeException('write');
                            }
                            if($kind===3)return $i; // exit with unfinished native watch, must drain
                            $foreign=Fiber::suspend([$ticket,$kind]);
                            // Ignore the value purportedly returned by the scheduler.
                            if(saker_experimental_context_take($foreign)!==false)throw new RuntimeException('foreign completion');
                            $status=saker_experimental_context_take($ticket);
                            if($status!==[1,0,-2][$kind]||saker_experimental_context_take($ticket)!==false)throw new RuntimeException('completion status');
                            if($kind===0&&fread($s,1024)!==$payload)throw new RuntimeException('echo');
                            if(saker_experimental_context_read()!==['tag'=>$tag])throw new RuntimeException('context state');
                        }finally{fclose($s);}
                    }
                    return $i;
                });
            });
            $fibers[$i]=$f;$event=$f->start();
            if($f->isTerminated()){$results[$i]=$f->getReturn();unset($fibers[$i]);}
            else{
                [$ticket,$kind]=$event;
                if(isset($issued[$ticket]))throw new RuntimeException('duplicate ticket');
                $issued[$ticket]=true;$waiting[$ticket]=[$i,$kind];
            }
            unset($f);
        }
        while($waiting){
            $event=false;
            foreach($waiting as $ticket=>[$i,$kind]){
                if($kind===2){
                    if(!saker_experimental_io_cancel($ticket))throw new RuntimeException('cancel');
                    $event=[$ticket,-2];break;
                }
            }
            if($event===false)$event=saker_experimental_io_next(10000);
            if(!is_array($event)||!isset($waiting[$event[0]]))throw new RuntimeException('unexpected ticket');
            [$i,$kind]=$waiting[$event[0]];unset($waiting[$event[0]]);
            $f=$fibers[$i];$new=$f->resume(0);
            if($f->isTerminated()){$results[$i]=$f->getReturn();unset($fibers[$i]);}
            else{
                [$ticket,$kind]=$new;
                if(isset($issued[$ticket]))throw new RuntimeException('reused ticket');
                $issued[$ticket]=true;$waiting[$ticket]=[$i,$kind];
            }
            unset($f);
        }
    }finally{
        foreach($waiting as $ticket=>$info)saker_experimental_io_cancel($ticket);
        foreach($fibers as $f){if($f->isSuspended()){try{$f->throw(new RuntimeException('cleanup'));}catch(Throwable){}}}
        unset($f);$fibers=[];
    }
    ksort($results);
    if(array_values($results)!==range(0,31)||$base!==['tag'=>null])throw new RuntimeException('result or base');
    header('Content-Type: application/json');
    echo json_encode(['id'=>$id,'auth'=>$auth,'body'=>hash('sha256',$body),'boot'=>$boot,'mode'=>$mode,'tickets'=>array_keys($issued),'count'=>count($results)],JSON_THROW_ON_ERROR);
},true);
