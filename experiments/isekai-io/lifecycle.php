<?php
declare(strict_types=1);
function lifecycle_probe(string $boot): void {
    $id=(string)($_GET['id']??'ready');
    $auth=$_SERVER['HTTP_AUTHORIZATION']??'';
    $body=file_get_contents('php://input');
    $cookie=$_COOKIE['probe']??'';
    $static=static function():int{static $calls=0;return ++$calls;};
    $obj=(object)['value'=>$id];
    $base=['tag'=>null,'nested'=>['n'=>0]];
    $GLOBALS['isekai_lifecycle_probe']=$id;
    $fibers=[];
    // Negative control: stock Zend Fiber globals and object identity are shared
    // within one request. Do NOT treat this as independent HTTP isolation.
    $negative=new Fiber(static function()use($obj,$id):void{
        $GLOBALS['isekai_lifecycle_probe']=$id.'-fiber';
        $obj->value=$id.'-fiber';
        Fiber::suspend();
    });
    $negative->start();
    if($GLOBALS['isekai_lifecycle_probe']!==$id.'-fiber'||$obj->value!==$id.'-fiber')throw new RuntimeException('unexpected stock Fiber semantics');
    $negative->resume();unset($negative,$GLOBALS['isekai_lifecycle_probe']);
    for($i=0;$i<32;$i++){
        $f=new Fiber(static function()use($base,$id,$i){
            return saker_experimental_context_run($base,static function()use($id,$i){
                $v=saker_experimental_context_read();
                if($v!==['tag'=>null,'nested'=>['n'=>0]])throw new RuntimeException('dirty context');
                $v['tag']=$id.'-'.$i;$v['nested']['n']=$i;
                saker_experimental_context_write($v);
                Fiber::suspend();
                if(saker_experimental_context_read()!==$v)throw new RuntimeException('context leak');
                return $i;
            });
        });
        $f->start();$fibers[]=$f;unset($f);
    }
    $excess=new Fiber(static function()use($base){
        try{saker_experimental_context_run($base,static fn()=>null);}
        catch(Error $e){return $e->getMessage()==='Isekai context capacity';}
        return false;
    });
    $excess->start();if(!$excess->getReturn())throw new RuntimeException('capacity not enforced');unset($excess);
    foreach(array_reverse(array_keys($fibers)) as $i){
        $f=$fibers[$i];$f->resume();
        if($f->getReturn()!==$i)throw new RuntimeException('wrong Fiber result');
        unset($fibers[$i],$f);
    }
    $again=new Fiber(static function()use($base){return saker_experimental_context_run($base,static fn()=>saker_experimental_context_read());});
    $again->start();if($again->getReturn()!==$base)throw new RuntimeException('bad recycle');unset($again);
    $s=stream_socket_client('tcp://127.0.0.1:'.(int)getenv('SAKER_FIBER_FIXTURE_PORT'),$errno,$err,1);
    if(!$s)throw new RuntimeException('socket');
    stream_set_blocking($s,false);
    $ticket=saker_experimental_io_watch($s,10000);
    if(!is_int($ticket))throw new RuntimeException('watch');
    // Intentionally abandon the readiness watch. Root seal must cancel before
    // Zend releases this stream; no need to wait for the 10 second timeout.
    fclose($s);unset($s);
    header('Content-Type: application/json');header('X-Isekai-Probe: '.$id);
    echo json_encode(['id'=>$id,'auth'=>$auth,'body'=>hash('sha256',$body),'cookie'=>$cookie,'boot'=>$boot,'ticket'=>$ticket,'static'=>$static(),'negative'=>true],JSON_THROW_ON_ERROR);
}
if(getenv('SAKER_LIFECYCLE_CLASSIC')==='1'){
    lifecycle_probe('classic');
}else{
    require_once dirname(__DIR__).'/compat.php';
    $boot=saker_run_once(static fn()=>bin2hex(random_bytes(8)));
    saker_on_request(static fn()=>lifecycle_probe($boot),true);
}
