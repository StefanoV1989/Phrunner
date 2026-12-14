<?php
declare(strict_types=1);
namespace Saker\Experimental;
use Fiber;
use RuntimeException;
use Throwable;

// Trusted, request-owned tasks only. No shared HTTP request contexts.
final class GroupedScope {
    private array $active=[],$waiting=[],$results=[];
    private bool $running=false;
    private int $deadline=0,$peak=0,$cursor=0,$serial=0,$switches=0;
    private ?int $current=null;
    private array $groups=[],$groupPeak=[];
    private int $limit;
    public function __construct(private readonly array $base,private readonly int $worlds,private readonly int $perWorld){
        $this->limit=$worlds*$perWorld;
        if($worlds<1||$worlds>8||$perWorld<1||$this->limit>64)throw new RuntimeException('invalid limit');
        $this->groups=array_fill(0,$worlds,[]);
        $this->groupPeak=array_fill(0,$worlds,0);
    }
    private function owned():int{
        $key=$this->current;
        if($key===null||!isset($this->active[$key])||Fiber::getCurrent()!==$this->active[$key][1])
            throw new RuntimeException('wrong owner');
        return $key;
    }
    public function readState():array{
        $key=$this->owned();return $this->groups[$this->active[$key][2]][$key];
    }
    public function writeState(array $state):void{
        $key=$this->owned();$this->groups[$this->active[$key][2]][$key]=$state;
    }
    public function ticket():int{return $this->owned();}
    private function step(int $key,bool $start,?Throwable $cancel=null):mixed{
        if($this->current!==null||Fiber::getCurrent()!==null)throw new RuntimeException('nested dispatch');
        $this->current=$key;$this->switches++;
        $f=$this->active[$key][1];
        try{return $cancel!==null?$f->throw($cancel):($start?$f->start():$f->resume());}
        finally{$this->current=null;}
    }
    public function awaitReadable($stream):void{
        $this->owned();
        if(!$this->running||!is_resource($stream)||get_resource_type($stream)!=='stream')
            throw new RuntimeException('invalid wait');
        if(hrtime(true)>=$this->deadline)throw new RuntimeException('deadline');
        Fiber::suspend($stream);
        $this->owned();
    }
    private function advance(int $key,bool $start):void{
        [$index,$f,$group]=$this->active[$key];
        $v=$this->step($key,$start);
        if($f->isTerminated()){
            $this->results[$index]=$f->getReturn();
            unset($this->groups[$group][$key],$this->active[$key]);return;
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
                    $group=null;
                    for($j=0;$j<$this->worlds;$j++){ $g=($this->cursor+$j)%$this->worlds;if(count($this->groups[$g])<$this->perWorld){$group=$g;$this->cursor=($g+1)%$this->worlds;break;}}
                    if($group===null)throw new RuntimeException('no World slot');
                    $key=++$this->serial;$this->active[$key]=[$i,$f,$group];$this->groups[$group][$key]=$this->base;
                    $this->groupPeak[$group]=max($this->groupPeak[$group],count($this->groups[$group]));
                    $this->peak=max($this->peak,count($this->active));
                    $this->advance($key,true);unset($f);
                }
                if(!$this->active)continue;
                if(!$this->waiting)throw new RuntimeException('no ready stream');
                $read=$this->waiting;$write=$except=null;$us=(int)ceil(max(0,$this->deadline-hrtime(true))/1000);
                if(!stream_select($read,$write,$except,intdiv($us,1000000),$us%1000000))throw new RuntimeException('read timeout');
                foreach($read as $key=>$s){unset($this->waiting[$key]);$this->advance($key,false);}
            }
            if($this->current!==null||array_sum(array_map('count',$this->groups))!==0)throw new RuntimeException('dirty group');
            ksort($this->results);return ['results'=>array_values($this->results),'peak'=>$this->peak,'group_peak'=>$this->groupPeak,'switches'=>$this->switches];
        }finally{
            $unclean=false;
            foreach($this->active as $key=>[$i,$f,$group]){
                if($f->isSuspended()){try{$this->step($key,false,new RuntimeException('scope cancelled'));}catch(Throwable){}}
                if(!$f->isTerminated())$unclean=true;
            }
            unset($f);$this->active=$this->waiting=$this->results=[];
            $this->running=false;$this->peak=0;$this->deadline=0;
            $this->current=null;$this->groups=array_fill(0,$this->worlds,[]);$this->groupPeak=array_fill(0,$this->worlds,0);$this->switches=0;
            if($unclean)throw new RuntimeException('scope did not drain');
        }
    }
}
