<?php
declare(strict_types=1);
// Local fixture only; no HTTP, application includes, database or extensions beyond CLI pcntl.
// Never fork the Saker/Tokio/Zend worker process. The generator is standalone.
if (PHP_SAPI !== 'cli' || !function_exists('pcntl_fork') || PHP_OS_FAMILY !== 'Linux' || $argc !== 5) exit(2);
[$script,$dir,$mode,$slots,$reserve]=$argv;
$slots=(int)$slots; $reserve=(int)$reserve;
if (!in_array($mode,['fresh','warm-reset','snapshot-sync','snapshot-async','fresh-async'],true) || $slots<1 || $slots>32 || $reserve<0 || $reserve>$slots) exit(2);
if (!is_dir($dir) || file_exists($dir.'/world.sock')) exit(2);
function bootstrap(): array {
    $routes=[];
    for($i=0;$i<4096;$i++) $routes['route-'.$i]=hash('sha256','fixture-'.$i);
    return ['routes'=>$routes,'mutable'=>(object)['identity'=>null]];
}
function local_state(?string $id, bool $reset=false): ?string {
    static $previous=null;
    if ($reset) { $previous=null; return null; }
    $old=$previous; $previous=$id; return $old;
}
function cleanup(array &$boot): void {
    // Real, bounded fixture cleanup; identical for every arm, no sleep.
    $boot['mutable']->identity=null;
    unset($GLOBALS['world_identity']); local_state(null,true);
    gc_collect_cycles();
}
function send_all($stream,string $msg): void {
    while ($msg!=='') {
        $n=fwrite($stream,$msg);
        if ($n===false || $n===0) throw new RuntimeException('write failed');
        $msg=substr($msg,$n);
    }
}
$boot=str_starts_with($mode,'snapshot') || $mode==='warm-reset' ? bootstrap():null;
$server=stream_socket_server('unix://'.$dir.'/world.sock',$errno,$error,STREAM_SERVER_BIND|STREAM_SERVER_LISTEN);
if ($server===false) throw new RuntimeException($error);
chmod($dir.'/world.sock',0600);
$children=[]; $counts=['spawned'=>0,'ready'=>0,'accepted'=>0,'responded'=>0,'cleaned'=>0,'failed'=>0,'peak_children'=>0,'peak_retiring'=>0];
$stopping=false;
pcntl_async_signals(true);
pcntl_signal(SIGTERM,static function()use(&$stopping){$stopping=true;});
pcntl_signal(SIGINT,static function()use(&$stopping){$stopping=true;});
function child($server,$control,?array $boot,string $mode): never {
    pcntl_signal(SIGTERM,SIG_DFL); pcntl_signal(SIGINT,SIG_DFL);
    $boot??=bootstrap();
    try {
        do {
            send_all($control,'R');
            $client=@stream_socket_accept($server,-1);
            if ($client===false) throw new RuntimeException('accept failed');
            send_all($control,'B'); stream_set_timeout($client,5);
            try {
                $id=fgets($client,129);
                if ($id===false || !preg_match('/\A[0-9a-f]{24}\n\z/D',$id)) throw new RuntimeException('bad request');
                $id=trim($id);
                $clean=$boot['mutable']->identity===null && !isset($GLOBALS['world_identity']) && local_state($id)===null;
                $boot['mutable']->identity=$id; $GLOBALS['world_identity']=$id;
                $cycle=new stdClass(); $cycle->self=$cycle; unset($cycle);
                $out=json_encode(['id'=>$id,'clean'=>$clean,'value'=>$boot['routes']['route-17']],JSON_THROW_ON_ERROR)."\n";
                send_all($client,$out); fclose($client); $client=null;
                send_all($control,'D');
                cleanup($boot);
                send_all($control,'C');
                if (!$clean) throw new RuntimeException('state leak');
            } finally { if (is_resource($client)) fclose($client); }
        } while ($mode==='warm-reset');
        fclose($control); fclose($server); exit(0);
    } catch (Throwable $e) { fwrite(STDERR,$e->getMessage()."\n"); exit(1); }
}
function spawn($server,array &$children,?array $boot,string $mode,array &$counts): void {
    // Even this controlled generator refuses fork if a background thread exists.
    if (count(glob('/proc/self/task/*'))!==1) throw new RuntimeException('generator is multithreaded');
    $pair=stream_socket_pair(STREAM_PF_UNIX,STREAM_SOCK_STREAM,STREAM_IPPROTO_IP);
    if ($pair===false) throw new RuntimeException('socketpair failed');
    // A shutdown arriving immediately after fork must not run the inherited
    // supervisor handler in the new child before it installs default handlers.
    if (!pcntl_sigprocmask(SIG_BLOCK,[SIGTERM,SIGINT],$oldMask)) throw new RuntimeException('sigmask failed');
    $pid=pcntl_fork();
    if ($pid===0) {
        pcntl_signal(SIGTERM,SIG_DFL); pcntl_signal(SIGINT,SIG_DFL);
        pcntl_sigprocmask(SIG_SETMASK,$oldMask);
        fclose($pair[0]); foreach($children as $c) fclose($c['control']);
        child($server,$pair[1],$boot,$mode);
    }
    pcntl_sigprocmask(SIG_SETMASK,$oldMask);
    if ($pid<0) { fclose($pair[0]); fclose($pair[1]); throw new RuntimeException('fork failed'); }
    fclose($pair[1]); stream_set_blocking($pair[0],false);
    $children[$pid]=['control'=>$pair[0],'state'=>'starting','retiring'=>false,'terminated'=>false];
    $counts['spawned']++; $counts['peak_children']=max($counts['peak_children'],count($children));
}
function consume(array &$child,array &$counts): void {
    $data=stream_get_contents($child['control']);
    if ($data===false) throw new RuntimeException('control read');
    foreach(str_split($data) as $event) {
        $expected=['R'=>['starting','cleaned'],'B'=>['ready'],'D'=>['busy'],'C'=>['done']];
        if (!isset($expected[$event]) || !in_array($child['state'],$expected[$event],true)) throw new RuntimeException('invalid lifecycle event '.$event);
        [$child['state'],$key]=match($event){'R'=>['ready','ready'],'B'=>['busy','accepted'],'D'=>['done','responded'],'C'=>['cleaned','cleaned']};
        $counts[$key]++;
    }
}
$async=str_ends_with($mode,'-async');
$limit=$slots+($async?$reserve:0);
try {
    while (!$stopping || $children) {
        foreach($children as $pid=>&$c) {
            consume($c,$counts);
            if ($async && in_array($c['state'],['done','cleaned'],true)) $c['retiring']=true;
            $result=pcntl_waitpid($pid,$status,WNOHANG);
            if ($result===$pid) {
                consume($c,$counts);
                if (!$c['terminated'] && (!pcntl_wifexited($status) || pcntl_wexitstatus($status)!==0 || $c['state']!=='cleaned')) $counts['failed']++;
                fclose($c['control']); unset($children[$pid]);
            } elseif ($result<0) throw new RuntimeException('waitpid failed');
            elseif ($stopping && !$c['terminated'] && in_array($c['state'],['starting','ready'],true)) {
                $c['terminated']=true; posix_kill($pid,SIGTERM);
            }
        }
        unset($c);
        $retiring=count(array_filter($children,static fn($c)=>$c['retiring']));
        $counts['peak_retiring']=max($counts['peak_retiring'],$retiring);
        if (!$stopping) {
            while (!$stopping && count($children)-$retiring<$slots && count($children)<$limit) spawn($server,$children,$boot,$mode,$counts);
            if (!file_exists($dir.'/ready') && count(array_filter($children,static fn($c)=>$c['state']==='ready')) >= $slots) file_put_contents($dir.'/ready','ready');
        }
        if ($counts['failed']>0) throw new RuntimeException('worker failed');
        if ($children) {
            $r=array_column($children,'control'); $w=$e=[];
            @stream_select($r,$w,$e,0,1000);
        } else if (!$stopping) usleep(1000);
    }
} finally {
    foreach($children as $pid=>$c) { posix_kill($pid,SIGTERM); pcntl_waitpid($pid,$status); fclose($c['control']); }
    fclose($server); @unlink($dir.'/world.sock');
    $counts['self_usage']=getrusage(); $counts['child_usage']=getrusage(1);
    file_put_contents($dir.'/stats.json',json_encode($counts,JSON_THROW_ON_ERROR));
}
if ($counts['accepted']!==$counts['cleaned'] || $counts['responded']!==$counts['cleaned'] || $counts['failed']!==0) exit(1);
