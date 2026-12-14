<?php
declare(strict_types=1);
// Explicit value-only World model. Not Zend/SAPI virtualization.
namespace Saker\Experimental;
use Fiber;
use RuntimeException;
use Throwable;
use ReflectionReference;

final class ValueWorldRegistry {
    private array $base;
    private array $worlds=[];
    private int $serial=0;
    private ?int $current=null;
    private bool $running=false;
    private bool $poisoned=false;
    private int $switches=0;
    public function __construct(array $base,private readonly int $capacity=32){
        if($capacity<1||$capacity>512)throw new RuntimeException('capacity');
        self::validate($base);
        $this->base=$base;
    }
    private static function validate(mixed $v,int $depth=0):void{
        if($depth>24)throw new RuntimeException('depth');
        if(is_array($v)){
            foreach($v as $k=>$x){
                if(ReflectionReference::fromArrayElement($v,$k)!==null)throw new RuntimeException('reference forbidden');
                self::validate($x,$depth+1);
            }
        }elseif(!is_null($v)&&!is_scalar($v))throw new RuntimeException('non-value state forbidden');
    }
    private function owner():int{
        $id=$this->current;
        if(!$this->running||$id===null||!isset($this->worlds[$id])||Fiber::getCurrent()!==$this->worlds[$id]['fiber'])
            throw new RuntimeException('not owning World');
        return $id;
    }
    public function get(string $key):mixed{
        $id=$this->owner();
        return $this->worlds[$id]['state'][$key]??null;
    }
    public function set(string $key,mixed $value):void{
        $id=$this->owner();self::validate($value);
        // Native PHP array COW; no eager clone or serialization on switch.
        $this->worlds[$id]['state'][$key]=$value;
    }
    public function id():int{return $this->owner();}
    public function suspend():void{
        $this->owner();Fiber::suspend();
        $this->owner();
    }
    public function activeCount():int{return count($this->worlds);}
    public function base():array{return $this->base;}
    private function step(int $id,bool $start,?Throwable $cancel=null):void{
        if($this->current!==null||Fiber::getCurrent()!==null)throw new RuntimeException('nested switch');
        $f=$this->worlds[$id]['fiber'];
        $this->current=$id;$this->switches++;
        try{
            if($cancel!==null)$f->throw($cancel);
            elseif($start)$f->start();
            else $f->resume();
        }finally{$this->current=null;}
    }
    public function run(array $tasks):array{
        if($this->running||$this->poisoned||Fiber::getCurrent()!==null||count($tasks)>100000)throw new RuntimeException('run');
        foreach($tasks as $task)if(!$task instanceof \Closure)throw new RuntimeException('task');
        $tasks=array_values($tasks);$out=[];$next=0;$peak=0;$this->running=true;$this->switches=0;
        try{
            while($next<count($tasks)||$this->worlds){
                while($next<count($tasks)&&count($this->worlds)<$this->capacity){
                    $index=$next++;$task=$tasks[$index];$id=++$this->serial;
                    $f=new Fiber(static fn()=>$task());
                    $this->worlds[$id]=['fiber'=>$f,'state'=>$this->base,'index'=>$index];
                    $peak=max($peak,count($this->worlds));
                    $this->step($id,true);
                    if($f->isTerminated()){$v=$f->getReturn();self::validate($v);$out[$index]=$v;unset($this->worlds[$id]);}
                    unset($f);
                }
                foreach(array_keys($this->worlds) as $id){
                    $f=$this->worlds[$id]['fiber'];
                    if(!$f->isSuspended())throw new RuntimeException('not suspended');
                    $this->step($id,false);
                    if($f->isTerminated()){$v=$f->getReturn();self::validate($v);$out[$this->worlds[$id]['index']]=$v;unset($this->worlds[$id]);}
                    unset($f);
                }
            }
            ksort($out);return ['results'=>array_values($out),'peak'=>$peak,'switches'=>$this->switches];
        }finally{
            // Error path: never run a cancelled task in the next World.
            foreach(array_keys($this->worlds) as $id){
                $f=$this->worlds[$id]['fiber'];
                if($f->isSuspended()){
                    try{$this->step($id,false,new RuntimeException('cancelled'));}catch(Throwable){}
                }
                if(!$f->isTerminated())$this->poisoned=true;
                unset($f);
            }
            if(!$this->poisoned)$this->worlds=[];
            $this->current=null;$this->running=false;
            if($this->poisoned)throw new RuntimeException('undrained World: process must terminate');
        }
    }
}
