<?php
declare(strict_types=1);
if(PHP_SAPI!=='cli'||$argc!==8)exit(2);
[$script,$engine,$count,$width,$work,$worker,$port,$delay]=$argv;
$count=(int)$count;$width=(int)$width;$worker=(int)$worker;$port=(int)$port;$delay=(int)$delay;
if($count<1||$width<1||$width>64||!in_array($work,['io','mixed'],true)||!in_array($delay,[0,5,20],true))exit(2);
if(in_array($engine,['amp','amp-tokio'],true))require '/deps/vendor/autoload.php';
$broker=null;
if(str_ends_with($engine,'-tokio')){require __DIR__.'/bridge.php';$broker=new TokioProbe($port,$width);}
if(str_starts_with($engine,'openswoole')){
    if(!extension_loaded('openswoole'))throw new RuntimeException('missing openswoole');
    $want=$engine==='openswoole-fiber';
    ini_set('openswoole.use_fiber_context',$want?'1':'0');
    \OpenSwoole\Coroutine::set(['use_fiber_context'=>$want]);
    if((bool)ini_get('openswoole.use_fiber_context')!==$want)throw new RuntimeException('backend mismatch');
}
if($engine==='swoole'&&!extension_loaded('swoole'))throw new RuntimeException('missing swoole');
$results=[];
$task=static function(int $i,callable $exchange)use($worker,$work,$delay,&$results):void{
    $id=$worker.'-'.$i;$v='saker';$start=hrtime(true);
    if($work==='mixed')for($j=0;$j<500;$j++)$v=hash('sha256',$v);
    $payload=$id.' '.$v.' '.$delay."\n";
    $reply=$exchange($payload);
    if($reply!==$payload||isset($results[$i]))throw new RuntimeException('incorrect response: '.$id);
    $results[$i]=['id'=>$id,'digest'=>$v,'service_us'=>(hrtime(true)-$start)/1000];
};
$streamExchange=static function(string $payload,?callable $wait)use($port):string{
    $s=stream_socket_client('tcp://127.0.0.1:'.$port,$errno,$err,2);
    if(!$s)throw new RuntimeException('connect failed: '.$err);
    try{
        stream_set_timeout($s,2);
        if(fwrite($s,$payload)!==strlen($payload))throw new RuntimeException('short write');
        if($wait!==null)stream_set_blocking($s,false);
        $reply='';
        while(!str_contains($reply,"\n")){
            if($wait!==null)$wait($s);
            $chunk=fread($s,1024);
            if($chunk===false||($chunk===''&&(feof($s)||stream_get_meta_data($s)['timed_out'])))throw new RuntimeException('read failed');
            $reply.=$chunk;if(strlen($reply)>1024)throw new RuntimeException('oversize response');
        }
        return $reply;
    }finally{fclose($s);}
};
$coroutineExchange=static function(string $payload)use($engine,$port):string{
    if($engine==='swoole'){$class=\Swoole\Coroutine\Client::class;}
    else{$class=\OpenSwoole\Coroutine\Client::class;}
    $type=defined('SWOOLE_SOCK_TCP')?constant('SWOOLE_SOCK_TCP'):constant('OpenSwoole\\Constant::SOCK_TCP');
    $client=new $class($type);
    try{
        if(!$client->connect('127.0.0.1',$port,2.0))throw new RuntimeException('coroutine connect failed');
        if($client->send($payload)!==strlen($payload))throw new RuntimeException('coroutine short write');
        $reply='';
        while(!str_contains($reply,"\n")){
            $chunk=$client->recv(2.0);
            if($chunk===false||$chunk==='')throw new RuntimeException('coroutine read failed');
            $reply.=$chunk;if(strlen($reply)>1024)throw new RuntimeException('oversize response');
        }
        return $reply;
    }finally{$client->close();}
};
$t=hrtime(true);
try{
if($engine==='serial'){
    for($i=0;$i<$count;$i++)$task($i,static fn($p)=>$streamExchange($p,null));
}else{
    for($base=0;$base<$count;$base+=$width){
        $ids=range($base,min($count,$base+$width)-1);
        if($engine==='fiber'){
            $active=[];
            foreach($ids as $i){
                $f=new Fiber(static fn()=>$task($i,static fn($p)=>$streamExchange($p,static fn($s)=>Fiber::suspend($s))));
                $s=$f->start();
                if(!$f->isTerminated())$active[(int)$s]=[$f,$s];
            }
            while($active){
                $read=array_column($active,1);$write=null;$except=null;
                $n=stream_select($read,$write,$except,2);
                if(!$n)throw new RuntimeException('select timeout/error');
                foreach($read as $s){
                    $key=(int)$s;[$f]=$active[$key];unset($active[$key]);
                    $next=$f->resume();
                    if(!$f->isTerminated())$active[(int)$next]=[$f,$next];
                }
            }
        }elseif($engine==='fiber-tokio'){
            $active=[];
            foreach($ids as $i){
                $f=new Fiber(static fn()=>$task($i,static function($p)use($broker){
                    $reply=Fiber::suspend($broker->submit($p));
                    if($reply===null)throw new RuntimeException('Tokio exchange failed');
                    return $reply;
                }));
                $ticket=$f->start();$active[$ticket]=$f;
            }
            while($active){
                $read=[$broker->stream()];$write=$except=null;
                if(!stream_select($read,$write,$except,3))throw new RuntimeException('Tokio notification timeout');
                foreach($broker->ready() as [$ticket,$reply]){
                    if(!isset($active[$ticket]))throw new RuntimeException('unknown/duplicate ticket');
                    $f=$active[$ticket];unset($active[$ticket]);$f->resume($reply);
                    if(!$f->isTerminated())throw new RuntimeException('unexpected suspension');
                }
            }
        }elseif($engine==='amp-tokio'){
            $pending=[];$futures=[];
            $watcher=\Revolt\EventLoop::onReadable($broker->stream(),static function()use($broker,&$pending){
                foreach($broker->ready() as [$ticket,$reply]){
                    if(!isset($pending[$ticket]))throw new RuntimeException('unknown/duplicate ticket');
                    $suspension=$pending[$ticket];unset($pending[$ticket]);
                    if($reply===null)$suspension->throw(new RuntimeException('Tokio exchange failed'));
                    else $suspension->resume($reply);
                }
            });
            try{
                foreach($ids as $i)$futures[]=\Amp\async(static function()use($task,$i,$broker,&$pending){$task($i,static function($p)use($broker,&$pending){
                    $suspension=\Revolt\EventLoop::getSuspension();
                    $ticket=$broker->submit($p);$pending[$ticket]=$suspension;
                    return $suspension->suspend();
                });});
                \Amp\Future\await($futures);
                if($pending)throw new RuntimeException('unfinished tickets');
            }finally{\Revolt\EventLoop::cancel($watcher);}
        }elseif($engine==='amp'){
            $futures=[];
            foreach($ids as $i)$futures[]=\Amp\async(static fn()=>$task($i,static fn($p)=>$streamExchange($p,static function($s){
                $suspension=\Revolt\EventLoop::getSuspension();
                $watcher=\Revolt\EventLoop::onReadable($s,static function(string $id)use($suspension){
                    \Revolt\EventLoop::disable($id);$suspension->resume();
                });
                try{$suspension->suspend();}finally{\Revolt\EventLoop::cancel($watcher);}
            })));
            \Amp\Future\await($futures);
        }elseif($engine==='swoole'){
            \Swoole\Coroutine\run(static function()use($ids,$task,$coroutineExchange){
                foreach($ids as $i)\Swoole\Coroutine::create(static fn()=>$task($i,$coroutineExchange));
            });
        }elseif(str_starts_with($engine,'openswoole')){
            \OpenSwoole\Coroutine\run(static function()use($ids,$task,$coroutineExchange){
                foreach($ids as $i)\OpenSwoole\Coroutine::create(static fn()=>$task($i,$coroutineExchange));
            });
        }else throw new RuntimeException('unknown engine');
    }
}
if($broker!==null&&$broker->pending()!==0)throw new RuntimeException('outstanding broker operations');
}finally{if($broker!==null)$broker->close();}
ksort($results);
if(count($results)!==$count)throw new RuntimeException('lost tasks');
echo json_encode(['engine'=>$engine,'php'=>PHP_VERSION,'zts'=>(bool)PHP_ZTS,'swoole'=>phpversion('swoole'),'openswoole'=>phpversion('openswoole'),'fiber_context'=>ini_get('openswoole.use_fiber_context'),'elapsed_ns'=>hrtime(true)-$t,'peak_php_bytes'=>memory_get_peak_usage(true),'results'=>array_values($results)],JSON_THROW_ON_ERROR)."\n";
