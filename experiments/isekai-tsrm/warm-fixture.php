<?php
final class IsekaiWarmState { public int $value=7; public static int $counter=11; }
function isekai_warm_check(bool $ok,string $message):void {
    if (!$ok) throw new LogicException($message);
}
$state=saker_run_once(static function():array {
    $root=dirname(__DIR__);
    $id=bin2hex(random_bytes(12));
    file_put_contents($root.'/boots/'.$id,file_get_contents($root.'/.phrunner-generation'));
    return ['id'=>$id,'epoch'=>file_get_contents($root.'/.phrunner-generation'),'object'=>new IsekaiWarmState()];
});
saker_on_request(static function() use($state):void {
    $token=(int)($_GET['token']??0);
    isekai_warm_check($token>0,'token');
    isekai_warm_check($state['object']->value===7&&IsekaiWarmState::$counter===11,'resident state restored');
    isekai_warm_check(ini_get('precision')==='14','precision restored');
    isekai_warm_check($_COOKIE===['probe'=>'c'.$token],'cookie');
    isekai_warm_check($_POST===['value'=>'b'.$token]&&file_get_contents('php://input')==='value=b'.$token,'body');
    isekai_warm_check($_SERVER['HTTP_X_PROBE']==='h'.$token,'header');
    isekai_warm_check(!headers_sent(),'header state');
    if(isset($_GET['fail']))throw new RuntimeException('intentional request failure');
    $state['object']->value=$token;IsekaiWarmState::$counter=$token;
    ini_set('precision','9');
    header('Content-Type: application/json');
    header('X-Isekai-Token: '.$token);
    setcookie('probe','r'.$token);
    echo json_encode(['boot'=>$state['id'],'epoch'=>$state['epoch'],'token'=>$token],JSON_THROW_ON_ERROR);
},true);
