<?php
declare(strict_types=1);
// CI-only prototype: one trusted synthetic application, no DB or sessions,
// no inherited external sockets, no PHP worker threads in the master.
if (getenv('GITHUB_ACTIONS') !== 'true') throw new RuntimeException('CI fixture only');
use Symfony\Component\HttpFoundation\Request;
use Illuminate\Contracts\Http\Kernel as LaravelKernel;
const FRAME_LIMIT = 1048576;
function exact($s,int $n): string {
    $buf='';
    while(strlen($buf)<$n){
        $part=fread($s,$n-strlen($buf));
        if($part===false||$part==='')throw new RuntimeException('truncated IPC frame');
        $buf.=$part;
    }
    return $buf;
}
function receive($s): array {
    $n=unpack('N',exact($s,4))[1];
    if($n<1||$n>FRAME_LIMIT)throw new RuntimeException('IPC frame limit');
    return json_decode(exact($s,$n),true,32,JSON_THROW_ON_ERROR);
}
function sendFrame($s,array $data): void {
    $body=json_encode($data,JSON_THROW_ON_ERROR);
    if(strlen($body)>FRAME_LIMIT)throw new RuntimeException('IPC response limit');
    $packet=pack('N',strlen($body)).$body;
    for($off=0,$n=strlen($packet);$off<$n;){
        $w=fwrite($s,substr($packet,$off));
        if(!$w)throw new RuntimeException('IPC write failed');
        $off+=$w;
    }
}
$root=getenv('ISEKAI_SNAPSHOT_APP');
$framework=getenv('ISEKAI_SNAPSHOT_FRAMEWORK');
$socket=getenv('ISEKAI_SNAPSHOT_SOCKET');
$width=(int)getenv('ISEKAI_SNAPSHOT_WIDTH');
if(!$root||!$socket||!in_array($framework,['symfony','laravel'],true)||$width<1||$width>32
   ||getenv('SAKER_FIXTURE_DB')==='1')throw new RuntimeException('Invalid snapshot fixture');
chdir($root);
require $root.'/vendor/autoload.php';
$master=isekai_snapshot_pid();
$boot=bin2hex(random_bytes(8));
if($framework==='symfony'){
    require $root.'/Kernel.php';
    $kernel=new FixtureKernel($boot);
    $kernel->boot();
    $container=$kernel->getContainer();
    $container->get('router')->getMatcher();
    // Ensure the unreset service is actually inherited from the master.
    $container->get('fixture.unreset');
    $container->get('fixture.state');
    $handle=static function(Request $request) use($kernel) {
        $response=$kernel->handle($request);
        $kernel->terminate($request,$response);
        return $response;
    };
}else{
    $app=require $root.'/bootstrap/app.php';
    $app->instance('fixture.boot',bin2hex(random_bytes(8)));
    $app->instance('fixture.autoload',$boot);
    $app->scoped('fixture.scope',static fn()=>request()->header('X-Fixture-Identity'));
    $app->instance('request',\Illuminate\Http\Request::create('/'));
    $kernel=$app->make(LaravelKernel::class);
    $kernel->bootstrap();
    $handle=static function(Request $request) use($kernel) {
        $request=\Illuminate\Http\Request::createFromBase($request);
        $response=$kernel->handle($request);
        $kernel->terminate($request,$response);
        return $response;
    };
}
// No request has executed. Arm the fork boundary before opening the sole
// IPC listening socket. The kernel/container is never touched by the master again.
isekai_snapshot_arm();
isekai_snapshot_fork_floor();
umask(0077);
// Match bounded gateway admission; do not rely on PHP's default backlog.
$context=stream_context_create(['socket'=>['backlog'=>128]]);
$listener=stream_socket_server('unix://'.$socket,$errno,$error,STREAM_SERVER_BIND|STREAM_SERVER_LISTEN,$context);
if($listener===false)throw new RuntimeException('Snapshot listener failed');
$children=[];$seq=0;$spawned=0;$reaped=0;$failed=0;
function childOnce($listener,callable $handle,int $master,int $seq): void {
    $sample=($seq%128)===0;
    $client=stream_socket_accept($listener,-1);
    fclose($listener);
    if($client===false)throw new RuntimeException('Snapshot accept failed');
    stream_set_timeout($client,10);
    try{
        $t0=$sample?hrtime(true):0;
        $job=receive($client);
        $method=$job['method'];$uri=$job['uri'];$body=$job['body'];
        if(!is_string($method)||!is_string($uri)||!is_string($body)||!str_starts_with($uri,'/'))throw new RuntimeException('Invalid job');
        $server=['SERVER_PROTOCOL'=>'HTTP/1.1','SERVER_NAME'=>'localhost','SERVER_PORT'=>80,'HTTP_HOST'=>'localhost','REMOTE_ADDR'=>'127.0.0.1'];
        $cookies=[];$form=[];
        foreach($job['headers'] as [$name,$value]){
            $key=strtoupper(str_replace('-','_',$name));
            if($key==='CONTENT_TYPE'||$key==='CONTENT_LENGTH')$server[$key]=$value;
            else $server['HTTP_'.$key]=$value;
            if($key==='COOKIE')foreach(explode(';',$value) as $part){
                $kv=explode('=',trim($part),2);
                if(count($kv)===2)$cookies[urldecode($kv[0])]=urldecode($kv[1]);
            }
        }
        if($method==='POST'&&str_starts_with($server['CONTENT_TYPE']??'','application/x-www-form-urlencoded'))parse_str($body,$form);
        $request=Request::create($uri,$method,$form,$cookies,[],$server,$body);
        // Fresh process memory; no container/static/global reset and no
        // request-state scan. Termination still occurs before publication.
        $t1=$sample?hrtime(true):0;
        $response=$handle($request);
        $t2=$sample?hrtime(true):0;
        $content=$response->getContent();
        if(!is_string($content))throw new RuntimeException('Streaming unsupported in snapshot fixture');
        $headers=[];
        foreach($response->headers->all() as $name=>$values)foreach($values as $value)$headers[]=[$name,$value];
        $headers[]=['x-isekai-master',(string)$master];
        $headers[]=['x-isekai-child',(string)isekai_snapshot_pid()];
        $headers[]=['x-isekai-clone',(string)$seq];
        sendFrame($client,['status'=>$response->getStatusCode(),'headers'=>$headers,'body'=>$content]);
        if($sample){
            $t3=hrtime(true);
            file_put_contents('php://stderr',sprintf("ISEKAI_SNAPSHOT_PHASE seq=%d prepare_us=%.3f dispatch_us=%.3f reply_us=%.3f\n",$seq,($t1-$t0)/1000,($t2-$t1)/1000,($t3-$t2)/1000));
        }
    }finally{fclose($client);}
}
try{
    while(!isekai_snapshot_stopping()){
        while(count($children)<$width&&!isekai_snapshot_stopping()){
            ++$seq;
            $pid=isekai_snapshot_fork();
            if($pid<0)break;
            if($pid===0){
                // Do not execute the master's finally/reaping path in a child.
                // The child ends after one complete response. PHP normal
                // shutdown is outside the published response's critical path.
                try {
                    childOnce($listener,$handle,$master,$seq);
                } catch (Throwable $e) {
                    // Only fixture diagnostics; never print request data.
                    file_put_contents("php://stderr","ISEKAI_SNAPSHOT_CHILD_ERROR seq=$seq type=".get_class($e)." line=".$e->getLine()."\n");
                    throw $e;
                }
                return;
            }
            $children[$pid]=true;++$spawned;
        }
        if($spawned===$width){echo "ISEKAI_SNAPSHOT_READY master=$master width=$width\n";flush();}
        if(isekai_snapshot_stopping())break;
        $result=isekai_snapshot_wait();
        if($result===null)continue;
        if(!isset($children[$result['pid']]))throw new RuntimeException('Unknown child');
        unset($children[$result['pid']]);++$reaped;
        if($result['status']!==0&&!isekai_snapshot_stopping()){
            ++$failed;
            error_log('ISEKAI_SNAPSHOT_CHILD_EXIT pid='.$result['pid'].' status='.$result['status']);
            throw new RuntimeException('Snapshot child failed');
        }
    }
}finally{
    // The child inherits a copy of this array, but must never kill siblings
    // or unlink the master socket during its own shutdown.
    if(isekai_snapshot_pid()===$master){
        fclose($listener);
        foreach(array_keys($children) as $pid)isekai_snapshot_kill($pid);
        while($children){
            $result=isekai_snapshot_wait();
            if($result===null)continue;
            if(!isset($children[$result['pid']]))throw new RuntimeException('Unknown drained child');
            unset($children[$result['pid']]);++$reaped;
        }
        @unlink($socket);
        echo "ISEKAI_SNAPSHOT_DRAINED master=$master spawned=$spawned reaped=$reaped failed=$failed\n";
    }
}
