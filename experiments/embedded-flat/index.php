<?php
declare(strict_types=1);
require_once dirname(__DIR__).'/compat.php';
require_once dirname(__DIR__).'/GroupedScope.php';
require_once dirname(__DIR__).'/FlatScope.php';
use Saker\Experimental\GroupedScope;
use Saker\Experimental\FlatScope;
$boot=saker_run_once(static fn()=>bin2hex(random_bytes(8)));
$base=saker_run_once(static fn()=>['routes'=>array_fill(0,4096,'route'),'auth'=>null,'nested'=>['token'=>null]]);
saker_on_request(static function()use($boot,$base):void{
    header('Content-Type: application/json');
    $id=(string)($_GET['id']??'ready');$work=(string)($_GET['work']??'io');
    $n=(int)($_GET['n']??8);$width=(int)($_GET['width']??32);$groups=(int)($_GET['groups']??1);
    if(!preg_match('/^[a-zA-Z0-9-]{1,64}$/D',$id)||$n<1||$n>64||!in_array($work,['io','cpu','mixed'],true))throw new RuntimeException('invalid request');
    if(($_GET['retain']??'')==='1'){
        $f=new Fiber(static function(){Fiber::suspend('private');});
        $f->start();$GLOBALS['fixture_retained_fiber']=$f;echo '{"unexpected":true}';return;
    }
    $auth=$_SERVER['HTTP_AUTHORIZATION']??'';$cookie=$_COOKIE['identity']??'';$body=file_get_contents('php://input');
    if($groups<1||$width<1||$width%$groups!==0)throw new RuntimeException('invalid layout');
    $layout=(string)($_GET['layout']??'grouped');
    if(!in_array($layout,['grouped','flat','lazy','direct'],true)||($layout!=='grouped'&&$groups!==1)||($layout==='direct'&&$work!=='cpu'))throw new RuntimeException('invalid layout');
    $scope=$layout==='grouped'?new GroupedScope($base,$groups,intdiv($width,$groups)):new FlatScope($base,$width,$layout!=='flat',$layout==='direct');$tasks=[];$port=(int)getenv('SAKER_FIBER_FIXTURE_PORT');
    for($i=0;$i<$n;$i++)$tasks[]=static function()use($scope,$id,$i,$work,$port,$auth,$cookie,$body){
        $key=$id.'-'.$i;$ticket=$scope->ticket();$state=$scope->readState();
        if($state['auth']!==null||$state['nested']['token']!==null||$state['routes'][17]!=='route')throw new RuntimeException('dirty base');
        $state['auth']=$key;$state['nested']['token']=$key;if($i%8===0)$state['routes'][17]=$key;
        $scope->writeState($state);unset($state);
        $digest='saker';$iters=$work==='cpu'?3500:($work==='mixed'?500:0);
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
        $state=$scope->readState();
        if($scope->ticket()!==$ticket||$state['auth']!==$key||$state['nested']['token']!==$key||$state['routes'][17]!==($i%8===0?$key:'route'))throw new RuntimeException('context leak');
        return [$key,$digest,hash('sha256',$body)];
    };
    $result=$scope->run($tasks,5000);
    if($base['auth']!==null||$base['nested']['token']!==null||$base['routes'][17]!=='route')throw new RuntimeException('base mutated');
    $jit=opcache_get_status(false)['jit']??[];
    header('X-Fixture-Identity: '.$id);
    echo json_encode(['id'=>$id,'auth'=>$auth,'cookie'=>$cookie,'body_hash'=>hash('sha256',$body),'boot'=>$boot,'zts'=>(bool)PHP_ZTS,'sapi'=>PHP_SAPI,'jit'=>['on'=>$jit['on']??false,'kind'=>$jit['kind']??null],'layout'=>$layout,'peak'=>$result['peak'],'group_peak'=>$result['group_peak'],'switches'=>$result['switches'],'results'=>$result['results']],JSON_THROW_ON_ERROR);
},true);
