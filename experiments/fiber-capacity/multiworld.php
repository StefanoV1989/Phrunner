<?php
declare(strict_types=1);
// Controlled CLI fixture: one OS process / one PHP thread / many cooperative
// Fibers. World state is EXPLICITLY local. No general Zend isolation is claimed.
if (PHP_SAPI!=='cli' || $argc!==8 || !class_exists(Fiber::class)) exit(2);
[$script,$socket,$gate,$worker,$count,$policy,$workload,$max]=$argv;
$count=(int)$count; $max=(int)$max; $worker=(int)$worker;
if ($count<1 || $count>100000 || $max<1 || $max>512 || !in_array($policy,['serial','fixed','adaptive','adaptive-v2'],true) || !in_array($workload,['cpu','io','mixed','phase','pulse'],true)) exit(2);
$bootstrap=[];
for($i=0;$i<4096;$i++) $bootstrap[$i]=hash('sha256','route-'.$i);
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
    $local=(object)['identity'=>$id,'mutable'=>[]];
    $local->mutable[]=$bootstrap[17];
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
    if($local->identity!==$id || $local->mutable!==[$bootstrap[17]])throw new RuntimeException('world state changed');
    return [$id,$digest,$bootstrap[17]];
}
$cap=match($policy){'serial'=>1,'adaptive'=>min(2,$max),'adaptive-v2'=>min(8,$max),default=>$max};
$peakCap=$cap;$peakActive=0;$next=0;$done=0;$active=[];$results=[];$changes=[];
$start=hrtime(true);$windowStart=$start;$busy=0;$windowDone=0;$waitNs=0;$windowWaits=0;$highDutyStreak=0;
function account(int $started):void {global $busy;$busy+=hrtime(true)-$started;}
function finish(int $id):void {
    global $active,$results,$done,$windowDone;
    $w=$active[$id]; $result=$w['fiber']->getReturn();
    if($result[0]!==$w['id'] || isset($results[$id])) throw new RuntimeException('wrong or duplicate completion');
    $results[$id]=['id'=>$result[0],'digest'=>$result[1],'route'=>$result[2],'us'=>(hrtime(true)-$w['start'])/1000];
    unset($active[$id]);$done++;$windowDone++;
}
while($done<$count){
    while($next<$count && count($active)<$cap){
        $n=$next++;$id=$worker.'-'.$n;
        $kind=match($workload){'phase'=>$n<intdiv($count,2)?'io':'cpu','pulse'=>['io','cpu','mixed','cpu'][intdiv($n,128)%4],default=>$workload};
        $iterations=match($kind){'cpu'=>3500,'mixed'=>500,default=>0};
        $io=$kind!=='cpu';
        $fiber=new Fiber(static fn()=>world($id,$bootstrap,$socket,$iterations,$io));
        $active[$n]=['fiber'=>$fiber,'id'=>$id,'start'=>hrtime(true),'stream'=>null,'buffer'=>'','deadline'=>hrtime(true)+5_000_000_000];
        $peakActive=max($peakActive,count($active));
        $t=hrtime(true);$stream=$fiber->start();account($t);
        if($fiber->isTerminated())finish($n);
        else{
            if(!is_resource($stream))throw new RuntimeException('invalid suspension');
            $active[$n]['stream']=$stream;$windowWaits++;
        }
        // CPU-only requests terminate synchronously: return to adaptation
        // periodically instead of consuming the complete queue in this loop.
        if($windowDone>=16)break;
    }
    // V2 can increase admission before the first completions when all slots
    // actually suspended and dispatch was cheap. No growth when queue is empty.
    if($policy==='adaptive-v2' && count($active)===$cap && $cap<$max && $next<$count && $windowWaits>=$cap && $busy/max(1,$windowWaits)<500_000){
        $old=$cap;$cap=min($max,$cap*2);$peakCap=max($peakCap,$cap);
        $changes[]=['after'=>$done,'from'=>$old,'to'=>$cap,'reason'=>'saturated-waits','waits'=>$windowWaits];
        continue;
    }
    if(in_array($policy,['adaptive','adaptive-v2'],true) && ($windowDone>=16 || hrtime(true)-$windowStart>=100_000_000)){
        $now=hrtime(true);$duty=min(1,$busy/max(1,$now-$windowStart));$old=$cap;
        // Hysteresis; decreasing the cap only affects new admissions.
        if($policy==='adaptive'){
            if($duty>.85)$cap=max(1,intdiv($cap+1,2));
            elseif($duty<.55 && $windowWaits>0 && $next<$count)$cap=min($max,max($cap+1,$cap*2));
        }else{
            // Avoid mistaking the completion tail of an I/O burst for CPU load.
            $highDutyStreak=$duty>.85 && $windowWaits===0 && !$active && $next<$count?$highDutyStreak+1:0;
            if($highDutyStreak>=2){$cap=max(1,intdiv($cap+1,2));$highDutyStreak=0;}
            elseif($duty<.65 && $windowWaits>0 && $next<$count)$cap=min($max,$cap*2);
        }
        if($cap!==$old)$changes[]=['after'=>$done,'from'=>$old,'to'=>$cap,'busy_fraction'=>$duty,'waits'=>$windowWaits];
        $peakCap=max($peakCap,$cap);$windowStart=$now;$busy=0;$windowDone=0;$windowWaits=0;
    }elseif(!in_array($policy,['adaptive','adaptive-v2'],true) && $windowDone>=16){$windowDone=0;}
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
                $fiber=$active[$n]['fiber'];$fiber->resume($active[$n]['buffer']);
                if(!$fiber->isTerminated())throw new RuntimeException('unexpected suspension');
                finish($n);
            }
            account($t);
        }
    }
}
if(count($results)!==$count || $active)throw new RuntimeException('unfinished worlds');
ksort($results);
echo json_encode(['worker'=>$worker,'count'=>$count,'elapsed_ns'=>hrtime(true)-$start,'wait_ns'=>$waitNs,'peak_cap'=>$peakCap,'peak_active'=>$peakActive,'changes'=>$changes,'usage'=>getrusage(),'peak_php_bytes'=>memory_get_peak_usage(true),'results'=>array_values($results)],JSON_THROW_ON_ERROR)."\n";
