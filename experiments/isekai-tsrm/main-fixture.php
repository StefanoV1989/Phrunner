<?php
// Trusted opt-in test of the actual main server, with explicit timer yields.
function fixed32_check(bool $ok,string $reason):void { if (!$ok) throw new LogicException($reason); }
final class Fixed32MainState { public static int $token=0; }
$token=(int)($_GET['token']??0);
$delay=(int)($_GET['delay']??0);
$dir=dirname(__DIR__).'/signals';
fixed32_check($token>0 && Fixed32MainState::$token===0,'fresh state');
Fixed32MainState::$token=$token;
$check=static function() use($token):void {
    fixed32_check($_COOKIE['probe']==='c'.$token,'cookie');
    fixed32_check($_SERVER['HTTP_X_PROBE']==='h'.$token,'header');
    fixed32_check($_SERVER['PHP_AUTH_USER']==='user'.$token&&$_SERVER['PHP_AUTH_PW']==='pass'.$token,'auth');
    fixed32_check($_POST===['value'=>'b'.$token]&&file_get_contents('php://input')==='value=b'.$token,'POST/body');
    fixed32_check(Fixed32MainState::$token===$token,'static');
};
$check();
header('Content-Type: text/plain');
header('X-Isekai-Token: '.$token);
setcookie('probe','r'.$token);
ob_start();
echo 'start:'.$token.'|';
file_put_contents($dir.'/'.$token.'.ready','1');
try {
    if($delay>0) {
        fixed32_check(Fiber::suspend($delay)===true,'resume');
        $check();
        fixed32_check(Fiber::suspend(5)===true,'second resume');
        $check();
    }
    fixed32_check(ob_get_contents()==='start:'.$token.'|','output isolation');
    echo 'end:'.$token;
    http_response_code(201);
} finally {
    file_put_contents($dir.'/'.$token.'.done','1');
}
ob_end_flush();
