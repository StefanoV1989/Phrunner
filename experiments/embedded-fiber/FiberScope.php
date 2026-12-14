<?php
declare(strict_types=1);
namespace Saker\Experimental;
use Fiber;
use RuntimeException;
use Throwable;

// Trusted, request-owned tasks only. No shared HTTP request contexts.
final class FiberScope {
    private array $active=[],$waiting=[],$results=[];
    private bool $running=false;
    private int $deadline=0,$peak=0;
    public function __construct(private readonly int $limit=32){
        if($limit<1||$limit>64)throw new RuntimeException('invalid limit');
    }
    public function awaitReadable($stream):void{
        $f=Fiber::getCurrent();
        if(!$this->running||!$f||!isset($this->active[spl_object_id($f)])||!is_resource($stream)||get_resource_type($stream)!=='stream')
            throw new RuntimeException('invalid wait');
        if(hrtime(true)>=$this->deadline)throw new RuntimeException('deadline');
        Fiber::suspend($stream);
    }
    private function advance(int $key,bool $start):void{
        [$index,$f]=$this->active[$key];
        $v=$start?$f->start():$f->resume();
        if($f->isTerminated()){
            $this->results[$index]=$f->getReturn();
            unset($this->active[$key]);return;
        }
        if(!is_resource($v)||get_resource_type($v)!=='stream')throw new RuntimeException('unsupported suspension');
        foreach($this->waiting as $s)if($s===$v)throw new RuntimeException('shared stream');
        $this->waiting[$key]=$v;
    }
    public function run(array $tasks,int $timeoutMs=2000):array{
        if($this->running||Fiber::getCurrent()!==null||$timeoutMs<1||$timeoutMs>10000||count($tasks)>4096)throw new RuntimeException('invalid invocation');
        foreach($tasks as $task)if(!$task instanceof \Closure)throw new RuntimeException('expected closure');
        $tasks=array_values($tasks);$this->running=true;$this->deadline=hrtime(true)+$timeoutMs*1000000;$next=0;
        try{
            while($next<count($tasks)||$this->active){
                if(hrtime(true)>=$this->deadline)throw new RuntimeException('deadline');
                while($next<count($tasks)&&count($this->active)<$this->limit){
                    if(hrtime(true)>=$this->deadline)throw new RuntimeException('deadline');
                    $i=$next++;$task=$tasks[$i];$f=new Fiber(static fn()=>$task());
                    $key=spl_object_id($f);$this->active[$key]=[$i,$f];
                    $this->peak=max($this->peak,count($this->active));
                    $this->advance($key,true);unset($f);
                }
                if(!$this->active)continue;
                if(!$this->waiting)throw new RuntimeException('no ready stream');
                $read=$this->waiting;$write=$except=null;$us=(int)ceil(max(0,$this->deadline-hrtime(true))/1000);
                if(!stream_select($read,$write,$except,intdiv($us,1000000),$us%1000000))throw new RuntimeException('read timeout');
                foreach($read as $key=>$s){unset($this->waiting[$key]);$this->advance($key,false);}
            }
            ksort($this->results);return ['results'=>array_values($this->results),'peak'=>$this->peak];
        }finally{
            $unclean=false;
            foreach($this->active as [$i,$f]){
                if($f->isSuspended()){try{$f->throw(new RuntimeException('scope cancelled'));}catch(Throwable){}}
                if(!$f->isTerminated())$unclean=true;
            }
            unset($f);$this->active=$this->waiting=$this->results=[];
            $this->running=false;$this->peak=0;$this->deadline=0;
            if($unclean)throw new RuntimeException('scope did not drain');
        }
    }
}
