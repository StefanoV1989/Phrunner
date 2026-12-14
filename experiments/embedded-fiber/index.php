<?php
declare(strict_types=1);
require_once dirname(__DIR__).'/compat.php';
require_once dirname(__DIR__).'/FiberScope.php';
use Saker\Experimental\FiberScope;
$boot=saker_run_once(static fn()=>bin2hex(random_bytes(8)));
saker_on_request(static function()use($boot):void{
    header('Content-Type: application/json');
    $id=(string)($_GET['id']??'ready');$work=(string)($_GET['work']??'io');
    $n=(int)($_GET['n']??8);$width=(int)($_GET['width']??8);
    if(!preg_match('/^[a-zA-Z0-9-]{1,64}$/D',$id)||$n<1||$n>64||!in_array($work,['io','cpu','mixed'],true))throw new RuntimeException('invalid request');
    if(($_GET['retain']??'')==='1'){
        $f=new Fiber(static function(){Fiber::suspend('private');});
        $f->start();$GLOBALS['fixture_retained_fiber']=$f;echo '{"unexpected":true}';return;
    }
    $auth=$_SERVER['HTTP_AUTHORIZATION']??'';$cookie=$_COOKIE['identity']??'';$body=file_get_contents('php://input');
    $scope=new FiberScope($width);$tasks=[];$port=(int)getenv('SAKER_FIBER_FIXTURE_PORT');
    for($i=0;$i<$n;$i++)$tasks[]=static function()use($scope,$id,$i,$work,$port,$auth,$cookie,$body){
        $key=$id.'-'.$i;$digest='saker';$iters=$work==='cpu'?3500:($work==='mixed'?500:0);
        for($j=0;$j<$iters;$j++)$digest=hash('sha256',$digest);
        if($work!=='cpu'){
            $s=stream_socket_client('tcp://127.0.0.1:'.$port,$errno,$err,1);
            if(!$s)throw new RuntimeException('connect');
            try{
                $payload=$key.' '.$digest." 5\n";
                if(fwrite($s,$payload)!==strlen($payload))throw new RuntimeException('write');
                stream_set_blocking($s,false);$reply='';
                while(!str_contains($reply,"\n")){
                    $scope->awaitReadable($s);$v=fread($s,1024);
                    if($v===false||($v===''&&feof($s)))throw new RuntimeException('read');
                    $reply.=$v;if(strlen($reply)>1024)throw new RuntimeException('oversize');
                }
                if($reply!==$payload)throw new RuntimeException('identity');
            }finally{fclose($s);}
        }
        if(($_GET['id']??'ready')!==$id||($_SERVER['HTTP_AUTHORIZATION']??'')!==$auth||($_COOKIE['identity']??'')!==$cookie)
            throw new RuntimeException('request state changed');
        return [$key,$digest,hash('sha256',$body)];
    };
    $result=$scope->run($tasks,5000);
    $jit=opcache_get_status(false)['jit']??[];
    header('X-Fixture-Identity: '.$id);
    echo json_encode(['id'=>$id,'auth'=>$auth,'cookie'=>$cookie,'body_hash'=>hash('sha256',$body),'boot'=>$boot,'zts'=>(bool)PHP_ZTS,'sapi'=>PHP_SAPI,'jit'=>['on'=>$jit['on']??false,'kind'=>$jit['kind']??null],'peak'=>$result['peak'],'results'=>$result['results']],JSON_THROW_ON_ERROR);
},true);
