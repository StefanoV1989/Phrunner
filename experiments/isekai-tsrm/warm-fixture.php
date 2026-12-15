<?php
final class IsekaiWarmState { public int $value=7; public static int $counter=11; }
class IsekaiLateStaticParent { public static array $shared=['neutral'=>true]; }
final class IsekaiLateStaticChild extends IsekaiLateStaticParent { public static int $local=23; }
function isekai_warm_check(bool $ok,string $message):void {
    if (!$ok) throw new LogicException($message);
}
$state=saker_run_once(static function():array {
    $root=dirname(__DIR__);
    // Match the existing Warm native-runtime-state fixture: initialize
    // the class's runtime static table before the bootstrap snapshot.
    // Still mutate the static and object on EVERY logical request below.
    IsekaiWarmState::$counter=11;
    $id=bin2hex(random_bytes(12));
    // Distinct real SPL callback and extensions in each resident world.
    $loader=static function(string $class) use($id):void {};
    spl_autoload_register($loader);
    spl_autoload_extensions('.'.$id.'.php');
    $epoch=file_get_contents($root.'/.phrunner-generation');
    // Test instrumentation is not application code. Keep it outside
    // the watched app tree so a bootstrap does not trigger a deploy.
    file_put_contents(dirname($root).'/boots/'.$id,$epoch);
    return ['id'=>$id,'epoch'=>$epoch,'object'=>new IsekaiWarmState(),'loader'=>$loader];
});
saker_on_request(static function() use($state):void {
    $token=(int)($_GET['token']??0);
    isekai_warm_check($token>0,'token');
    isekai_warm_check($state['object']->value===7&&IsekaiWarmState::$counter===11,'resident state restored');
    isekai_warm_check(ini_get('precision')==='14','precision restored');
    isekai_warm_check(spl_autoload_functions()===[$state['loader']],'autoload callback world ownership');
    isekai_warm_check(spl_autoload_extensions()==='.' . $state['id'] . '.php','autoload extensions world ownership');
    isekai_warm_check($_COOKIE===['probe'=>'c'.$token],'cookie');
    isekai_warm_check($_POST===['value'=>'b'.$token]&&file_get_contents('php://input')==='value=b'.$token,'body');
    isekai_warm_check($_SERVER['HTTP_X_PROBE']==='h'.$token,'header');
    isekai_warm_check(!headers_sent(),'header state');
    if(isset($_GET['fail']))throw new RuntimeException('intentional request failure');
    // Neither late static table was materialized in run_once.
    isekai_warm_check(IsekaiLateStaticChild::$shared===['neutral'=>true]&&IsekaiLateStaticChild::$local===23,'late class statics restored');
    IsekaiLateStaticChild::$shared=['token'=>$token];
    IsekaiLateStaticChild::$local=$token;
    $state['object']->value=$token;IsekaiWarmState::$counter=$token;
    ini_set('precision','9');
    header('Content-Type: application/json');
    header('X-Isekai-Token: '.$token);
    setcookie('probe','r'.$token);
    $delay=(int)($_GET['delay']??0);
    if($delay>0){
        $signals=dirname(__DIR__,2).'/signals';
        ob_start();echo 'private:'.$token;
        file_put_contents($signals.'/'.$token.'.ready',$state['id']);
        try {
            isekai_warm_check(Fiber::suspend($delay)===true,'first resume');
            isekai_warm_check($state['object']->value===$token&&IsekaiWarmState::$counter===$token,'dirty state private');
            isekai_warm_check(ini_get('precision')==='9'&&$_COOKIE===['probe'=>'c'.$token]&&$_POST===['value'=>'b'.$token]&&file_get_contents('php://input')==='value=b'.$token,'suspended request state');
            isekai_warm_check(Fiber::suspend(5)===true,'second resume');
            isekai_warm_check(ob_get_contents()==='private:'.$token&&!headers_sent(),'private output buffer');
        } finally {
            ob_end_clean();
            file_put_contents($signals.'/'.$token.'.done','1');
        }
    }
    echo json_encode(['boot'=>$state['id'],'epoch'=>$state['epoch'],'token'=>$token],JSON_THROW_ON_ERROR);
},true);
