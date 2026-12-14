<?php
declare(strict_types=1);
// Controlled scheduler microbenchmark; explicit local state, no application isolation claim.
if(PHP_SAPI!=='cli'||$argc!==6)exit(2);
[$script,$engine,$count,$width,$work,$worker]=$argv;
$count=(int)$count;$width=(int)$width;$worker=(int)$worker;
if($count<1||$width<1||$width>64||!in_array($work,['switch','cpu','timer','mixed'],true))exit(2);
$iterations=match($work){'cpu'=>3500,'mixed'=>500,default=>0};
$delay=in_array($work,['timer','mixed'],true)?5000:0;
$results=[];
$task=static function(int $i,callable $pause)use($iterations,$delay,$worker,$work,&$results):void{
    $id=$worker.'-'.$i;$local=(object)['id'=>$id];$v='saker';
    $start=hrtime(true);
    for($n=0;$n<$iterations;$n++)$v=hash('sha256',$v);
    if($work!=='cpu')$pause($delay);
    if($local->id!==$id||isset($results[$i]))throw new RuntimeException('incorrect identity');
    $results[$i]=['id'=>$id,'digest'=>$v,'service_us'=>(hrtime(true)-$start)/1000];
};
if($engine==='amp')require '/deps/vendor/autoload.php';
if(str_starts_with($engine,'openswoole')){
    if(!extension_loaded('openswoole'))throw new RuntimeException('missing openswoole');
    $want=$engine==='openswoole-fiber';
    if(!ini_set('openswoole.use_fiber_context',$want?'1':'0') && (bool)ini_get('openswoole.use_fiber_context')!==$want)throw new RuntimeException('cannot set backend');
    \OpenSwoole\Coroutine::set(['use_fiber_context'=>$want]);
    if((bool)ini_get('openswoole.use_fiber_context')!==$want)throw new RuntimeException('backend mismatch');
}
if($engine==='swoole'&&!extension_loaded('swoole'))throw new RuntimeException('missing swoole');
$t=hrtime(true);
$threadPeakSum=0;
if($engine==='parallel'||$engine==='parallel-multi'){
    // One independent interpreter per persistent runtime thread; no per-task startup.
    if(!PHP_ZTS||!extension_loaded('parallel'))throw new RuntimeException('missing ZTS parallel');
    $threads=$engine==='parallel-multi'?$width:1;
    if($threads>$count||$threads>8)throw new RuntimeException('invalid thread count');
    $runtimes=[];$futures=[];
    $job=static function(int $first,int $last,int $iterations,int $delay,int $worker):array{
        $rows=[];
        for($i=$first;$i<$last;$i++){
            $start=hrtime(true);$v='saker';
            for($n=0;$n<$iterations;$n++)$v=hash('sha256',$v);
            if($delay)usleep($delay);
            $rows[]=['id'=>$worker.'-'.$i,'digest'=>$v,'service_us'=>(hrtime(true)-$start)/1000];
        }
        return ['rows'=>$rows,'peak_php_bytes'=>memory_get_peak_usage(true)];
    };
    try {
        for($j=0;$j<$threads;$j++){
            $rt=new \parallel\Runtime();$runtimes[]=$rt;
            $futures[]=$rt->run($job,[intdiv($count*$j,$threads),intdiv($count*($j+1),$threads),$iterations,$delay,$worker]);
        }
        foreach($futures as $future){
            $part=$future->value();$threadPeakSum+=$part['peak_php_bytes'];
            foreach($part['rows'] as $row)$results[]=$row;
        }
    } finally {
        foreach($runtimes as $rt)$rt->close();
    }
}elseif($engine==='serial'){
    for($i=0;$i<$count;$i++)$task($i,static function(int $us){if($us)usleep($us);});
}else{
    // Fixed-size waves keep admission equal. This is not a continuously
    // replenished HTTP server; zero-delay waves measure scheduler overhead.
    for($base=0;$base<$count;$base+=$width){
        $ids=range($base,min($count,$base+$width)-1);
        if($engine==='fiber'){
            $active=[];
            foreach($ids as $i){
                $f=new Fiber(static fn()=>$task($i,static fn(int $us)=>Fiber::suspend(hrtime(true)+$us*1000)));
                $deadline=$f->start();
                if(!$f->isTerminated())$active[]=[$f,$deadline];
            }
            usort($active,static fn($a,$b)=>$a[1]<=>$b[1]);
            foreach($active as [$f,$deadline]){
                $remaining=$deadline-hrtime(true);if($remaining>0)usleep((int)ceil($remaining/1000));
                $f->resume();if(!$f->isTerminated())throw new RuntimeException('unexpected suspension');
            }
        }elseif($engine==='amp'){
            $futures=[];
            foreach($ids as $i)$futures[]=\Amp\async(static fn()=>$task($i,static fn(int $us)=>\Amp\delay($us/1e6)));
            \Amp\Future\await($futures);
        }elseif($engine==='swoole'){
            \Swoole\Coroutine\run(static function()use($ids,$task){
                foreach($ids as $i)\Swoole\Coroutine::create(static fn()=>$task($i,static function(int $us){
                    // Use integer milliseconds and a coroutine channel, avoiding sleep() signature differences.
                    $channel=new \Swoole\Coroutine\Channel(1);
                    $timer=\Swoole\Timer::after(max(1,(int)ceil($us/1000)),static function()use($channel){$channel->push(true);});
                    if($timer===false||$channel->pop(2.0)!==true)throw new RuntimeException('timer failed');
                }));
            });
        }elseif(str_starts_with($engine,'openswoole')){
            \OpenSwoole\Coroutine::run(static function()use($ids,$task){
                foreach($ids as $i)\OpenSwoole\Coroutine::create(static fn()=>$task($i,static function(int $us){
                    // Use integer milliseconds and a coroutine channel, avoiding sleep() signature differences.
                    $channel=new \OpenSwoole\Coroutine\Channel(1);
                    $timer=\OpenSwoole\Timer::after(max(1,(int)ceil($us/1000)),static function()use($channel){$channel->push(true);});
                    if($timer===false||$channel->pop(2.0)!==true)throw new RuntimeException('timer failed');
                }));
            });
        }else throw new RuntimeException('unknown engine');
    }
}
$elapsed=hrtime(true)-$t;
ksort($results);
if(count($results)!==$count)throw new RuntimeException('lost tasks');
echo json_encode(['engine'=>$engine,'php'=>PHP_VERSION,'zts'=>(bool)PHP_ZTS,'swoole'=>phpversion('swoole'),'openswoole'=>phpversion('openswoole'),'parallel'=>phpversion('parallel'),'fiber_context'=>ini_get('openswoole.use_fiber_context'),'elapsed_ns'=>$elapsed,'peak_php_bytes'=>memory_get_peak_usage(true),'thread_php_peak_sum'=>$threadPeakSum,'results'=>array_values($results)],JSON_THROW_ON_ERROR)."\n";
