<?php
declare(strict_types=1);
require_once dirname(__DIR__).'/compat.php';
$boot=saker_run_once(static fn()=>bin2hex(random_bytes(8)));
saker_on_request(static function()use($boot):void{
    $mode=(string)($_GET['mode']??'ready');$id=(string)($_GET['id']??'ready');
    $auth=$_SERVER['HTTP_AUTHORIZATION']??'';$body=file_get_contents('php://input');
    $s=stream_socket_client('tcp://127.0.0.1:'.(int)getenv('SAKER_FIBER_FIXTURE_PORT'),$errno,$err,1);
    if(!$s)throw new RuntimeException('socket');
    try{
        stream_set_blocking($s,false);
        $ticket=saker_experimental_io_watch($s,$mode==='timeout'?10:2000);
        if(!is_int($ticket))throw new RuntimeException('watch rejected');
        if($mode==='cancel'){
            if(!saker_experimental_io_cancel($ticket)||saker_experimental_io_cancel($ticket))throw new RuntimeException('cancel ownership');
        }elseif($mode==='abandon'){
            // Request guard must drain a pending watch before worker reuse.
        }elseif($mode==='timeout'){
            if(saker_experimental_io_next(2000)!==[$ticket,0])throw new RuntimeException('timeout');
        }else{
            $payload=$id." 5\n";
            if(fwrite($s,$payload)!==strlen($payload))throw new RuntimeException('write');
            $got=saker_experimental_io_next(2000);
            if($got!==[$ticket,1])throw new RuntimeException('readiness identity');
            $reply=fread($s,1024);if($reply!==$payload)throw new RuntimeException('echo');
        }
        header('Content-Type: application/json');
        echo json_encode(['id'=>$id,'ticket'=>$ticket,'mode'=>$mode,'auth'=>$auth,'body'=>hash('sha256',$body),'boot'=>$boot],JSON_THROW_ON_ERROR);
    }finally{fclose($s);}
},true);
