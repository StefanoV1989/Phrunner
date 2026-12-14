<?php
declare(strict_types=1);
require __DIR__.'/ValueWorldRegistry.php';
use Saker\Experimental\ValueWorldRegistry;
function check(bool $ok,string $message):void{if(!$ok)throw new RuntimeException($message);}
function reject(Closure $f):void{$ok=false;try{$f();}catch(RuntimeException){$ok=true;}check($ok,'expected rejection');}
$base=['router'=>array_fill(0,4096,'immutable-route'),'auth'=>null,'request'=>[],'nested'=>['token'=>null]];
$ref='secret';$bad=['x'=>['ref'=>&$ref]];
reject(static fn()=>new ValueWorldRegistry($bad));
reject(static fn()=>new ValueWorldRegistry(['object'=>new stdClass()]));
reject(static fn()=>new ValueWorldRegistry(['resource'=>STDOUT]));
$jit=opcache_get_status(false)['jit']??[];
$expectJit=($argv[1]??'off')==='tracing';
check((bool)($jit['on']??false)===$expectJit&&(!$expectJit||($jit['kind']??null)===5),'JIT configuration not active');
foreach([1,32,128,512] as $width){
    $r=new ValueWorldRegistry($base,$width);
    reject(static fn()=>$r->get('auth'));
    $count=4096;$tasks=[];$ids=[];
    for($i=0;$i<$count;$i++)$tasks[]=static function()use($r,$i,&$ids){
        $id=$r->id();check(!isset($ids[$id]),'duplicate world id');$ids[$id]=true;
        check($r->get('auth')===null&&$r->get('request')===[]&&$r->get('nested')===['token'=>null],'dirty baseline');
        $token='user-'.$i;
        $r->set('auth',$token);$r->set('request',['id'=>$id,'body'=>$token]);
        $nested=$r->get('nested');$nested['token']=$token;$r->set('nested',$nested);
        // Intentionally mutate a COW copy of a large shared base array.
        if($i%8===0){$routes=$r->get('router');$routes[17]=$token;$r->set('router',$routes);}
        for($j=0;$j<3;$j++){
            $r->suspend();
            check($r->id()===$id&&$r->get('auth')===$token&&$r->get('request')===['id'=>$id,'body'=>$token]&&$r->get('nested')===['token'=>$token],'context leak');
            check($r->get('router')[17]===($i%8===0?$token:'immutable-route'),'COW leak');
        }
        return [$id,$token];
    };
    $start=hrtime(true);$data=$r->run($tasks);$elapsed=(hrtime(true)-$start)/1e9;
    check($data['peak']===$width&&$data['switches']===$count*4&&$r->activeCount()===0,'scheduler accounting');
    foreach($data['results'] as $i=>$result)check($result[1]==='user-'.$i,'result identity');
    check($r->base()===$base,'base changed');
    $again=$r->run([static fn()=>[$r->id(),$r->get('auth')]]);
    check($again['results'][0][0]>$count&&$again['results'][0][1]===null,'reused ticket/state');
    // Cancel a suspended task in its own World, including its finally code.
    $r=new ValueWorldRegistry($base,2);
    $cancelled=false;
    reject(static function()use($r,&$cancelled){
        $r->run([static function()use($r,&$cancelled){$r->set('auth','cancel-me');try{$r->suspend();}finally{check($r->get('auth')==='cancel-me','cancel context');$cancelled=true;}},static function(){throw new RuntimeException('forced failure');}]);
    });
    check($cancelled&&$r->activeCount()===0,'cancel not drained');
    check($r->run([static fn()=>$r->get('auth')])['results']===[null],'dirty after cancellation');
    echo json_encode(['width'=>$width,'tasks'=>$count,'switches'=>$data['switches'],'rps'=>$count/$elapsed,'peak_php_bytes'=>memory_get_peak_usage(true),'jit'=>$jit],JSON_THROW_ON_ERROR)."\n";
}
// Negative control: ordinary PHP globals still leak across raw Fibers.
$a=new Fiber(static function(){ $GLOBALS['raw_world_auth']='A';Fiber::suspend();return $GLOBALS['raw_world_auth'];});
$b=new Fiber(static function(){ $GLOBALS['raw_world_auth']='B';});
$a->start();$b->start();$a->resume();
check($a->getReturn()==='B','negative control changed; investigate PHP behavior');
unset($GLOBALS['raw_world_auth']);
echo "SAKER_VALUE_WORLD_COW_OK\n";
