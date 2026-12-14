<?php
declare(strict_types=1);
// Controlled CLI fixture: one OS process / one PHP thread / many cooperative
// Fibers. World state is EXPLICITLY local. No general Zend isolation is claimed.
if (PHP_SAPI!=='cli' || $argc!==8 || !class_exists(Fiber::class)) exit(2);
[$script,$socket,$gate,$worker,$count,$policy,$workload,$max]=$argv;
$count=(int)$count; $max=(int)$max; $worker=(int)$worker;
if(!preg_match('/^([1-9][0-9]*)x([1-9][0-9]*)$/D',$policy,$m))exit(2);
$groups=(int)$m[1];$perGroup=(int)$m[2];
if($groups*$perGroup!==$max||$groups>32||$perGroup>128)exit(2);
$jit=opcache_get_status(false)['jit']??[];
if ($count<1 || $count>100000 || $max<1 || $max>512 || !in_array($workload,['cpu','io','mixed','phase','pulse'],true)) exit(2);
$bootstrap=[];
for($i=0;$i<4096;$i++) $bootstrap[$i]=hash('sha256','route-'.$i);
$base=['router'=>$bootstrap,'auth'=>null,'nested'=>['token'=>null]];
$worlds=array_fill(0,$groups,[]);
$groupPeak=array_fill(0,$groups,0);
$current=null;$switches=0;$cursor=0;
function context():array {
    global $current,$worlds;
    if($current===null)throw new RuntimeException('no active context');
    [$group,$id]=$current;
    $c=$worlds[$group][$id]??null;
    if(!$c||Fiber::getCurrent()!==$c['fiber'])throw new RuntimeException('wrong context owner');
    return $c['state'];
}
function updateContext(array $state):void{
    global $current,$worlds;
    context();[$group,$id]=$current;$worlds[$group][$id]['state']=$state;
}
function switchContext(int $group,int $id,bool $start,mixed $value=null):mixed{
    global $current,$worlds,$switches;
    if($current!==null||Fiber::getCurrent()!==null)throw new RuntimeException('nested dispatch');
    $current=[$group,$id];$switches++;
    try{$f=$worlds[$group][$id]['fiber'];return $start?$f->start():$f->resume($value);}
    finally{$current=null;}
}
$ready=$gate.'.'.$worker.'.ready';
file_put_contents($ready,'1');
$deadline=hrtime(true)+10_000_000_000;
while(!is_file($gate)){if(hrtime(true)>$deadline)throw new RuntimeException('start gate timeout');usleep(1000);}
function cpuWork(int $iterations):string {
    $v='saker-cpu';
    for($i=0;$i<$iterations;$i++) $v=hash('sha256',$v);
    return $v;
}
function world(string $id,array $bootstrap,string $path,int $iterations,bool $io):array {
    $state=context();
    if($state['auth']!==null||$state['nested']!==['token'=>null]||$state['router'][17]!==$bootstrap[17])throw new RuntimeException('dirty baseline');
    $state['auth']=$id;$state['nested']['token']=$id;
    if(crc32($id)%8===0)$state['router'][17]=$id;
    updateContext($state);unset($state);
    $digest=cpuWork($iterations);
    if($io){
        // Local trusted fixture only: connect/write are bounded but synchronous;
        // only the read wait is cooperative. Real driver hooks are future work.
        $s=stream_socket_client('unix://'.$path,$errno,$error,1);
        if($s===false)throw new RuntimeException('connect '.$error);
        try {
            stream_set_timeout($s,1);
            if(fwrite($s,$id."\n")!==strlen($id)+1)throw new RuntimeException('short write');
            stream_set_blocking($s,false);
            $echo=Fiber::suspend($s);
            if($echo!==$id."\n")throw new RuntimeException('wrong I/O identity');
        } finally {fclose($s);}
    }
    $state=context();
    if($state['auth']!==$id||$state['nested']['token']!==$id||$state['router'][17]!==(crc32($id)%8===0?$id:$bootstrap[17]))throw new RuntimeException('context leak');
    return [$id,$digest,$bootstrap[17]];
}
$cap=$max;
$peakCap=$cap;$peakActive=0;$next=0;$done=0;$active=[];$results=[];$changes=[];
$start=hrtime(true);$windowStart=$start;$busy=0;$windowDone=0;$waitNs=0;$windowWaits=0;$highDutyStreak=0;
function account(int $started):void {global $busy;$busy+=hrtime(true)-$started;}
function finish(int $id):void {
    global $active,$results,$done,$windowDone,$worlds;
    $w=$active[$id]; $result=$w['fiber']->getReturn();
    if($result[0]!==$w['id'] || isset($results[$id])) throw new RuntimeException('wrong or duplicate completion');
    $results[$id]=['id'=>$result[0],'digest'=>$result[1],'route'=>$result[2],'us'=>(hrtime(true)-$w['start'])/1000];
    unset($worlds[$w['group']][$id],$active[$id]);$done++;$windowDone++;
}
while($done<$count){
    while($next<$count && count($active)<$cap){
        $group=null;
        for($j=0;$j<$groups;$j++){$g=($cursor+$j)%$groups;if(count($worlds[$g])<$perGroup){$group=$g;$cursor=($g+1)%$groups;break;}}
        if($group===null)throw new RuntimeException('no group slot');
        $n=$next++;$id=$worker.'-'.$n;
        $kind=match($workload){'phase'=>$n<intdiv($count,2)?'io':'cpu','pulse'=>['io','cpu','mixed','cpu'][intdiv($n,128)%4],default=>$workload};
        $iterations=match($kind){'cpu'=>3500,'mixed'=>500,default=>0};
        $io=$kind!=='cpu';
        $fiber=new Fiber(static fn()=>world($id,$bootstrap,$socket,$iterations,$io));
        $worlds[$group][$n]=['fiber'=>$fiber,'state'=>$base];
        $groupPeak[$group]=max($groupPeak[$group],count($worlds[$group]));
        $active[$n]=['fiber'=>$fiber,'group'=>$group,'id'=>$id,'start'=>hrtime(true),'stream'=>null,'buffer'=>'','deadline'=>hrtime(true)+5_000_000_000];
        $peakActive=max($peakActive,count($active));
        $t=hrtime(true);$stream=switchContext($group,$n,true);account($t);
        if($fiber->isTerminated())finish($n);
        else{
            if(!is_resource($stream))throw new RuntimeException('invalid suspension');
            $active[$n]['stream']=$stream;$windowWaits++;
        }
        // CPU-only requests terminate synchronously: return to adaptation
        // periodically instead of consuming the complete queue in this loop.
        if($windowDone>=16)break;
    }
    if($windowDone>=16)$windowDone=0;
    if($active){
        $read=[];foreach($active as $n=>$w){if(hrtime(true)>$w['deadline'])throw new RuntimeException('world timeout');$read[$n]=$w['stream'];}
        $write=$except=[];$t=hrtime(true);
        $nready=stream_select($read,$write,$except,0,10000);
        $waitNs+=hrtime(true)-$t;
        if($nready===false)throw new RuntimeException('select failed');
        foreach($read as $n=>$s){
            $t=hrtime(true);$chunk=fread($s,128);
            if($chunk===false || ($chunk==='' && feof($s)))throw new RuntimeException('upstream EOF');
            $active[$n]['buffer'].=$chunk;
            if(strlen($active[$n]['buffer'])>128)throw new RuntimeException('oversized response');
            if(str_contains($active[$n]['buffer'],"\n")){
                $fiber=$active[$n]['fiber'];switchContext($active[$n]['group'],$n,false,$active[$n]['buffer']);
                if(!$fiber->isTerminated())throw new RuntimeException('unexpected suspension');
                finish($n);
            }
            account($t);
        }
    }
}
if(count($results)!==$count||$active||$current!==null||array_sum(array_map('count',$worlds))!==0||$base!==['router'=>$bootstrap,'auth'=>null,'nested'=>['token'=>null]])throw new RuntimeException('unfinished or dirty worlds');
ksort($results);
echo json_encode(['worker'=>$worker,'count'=>$count,'groups'=>$groups,'fibers_per_group'=>$perGroup,'group_peak'=>$groupPeak,'switches'=>$switches,'jit'=>$jit,'elapsed_ns'=>hrtime(true)-$start,'wait_ns'=>$waitNs,'peak_cap'=>$peakCap,'peak_active'=>$peakActive,'changes'=>$changes,'usage'=>getrusage(),'peak_php_bytes'=>memory_get_peak_usage(true),'results'=>array_values($results)],JSON_THROW_ON_ERROR)."\n";
