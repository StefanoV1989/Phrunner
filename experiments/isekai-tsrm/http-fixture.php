<?php
final class HttpIsekaiState { public static int $token = 0; }
function http_check(bool $ok, string $message): void {
    if (!$ok) throw new LogicException($message);
}
function isekai_http_handler(): void {
    $token = (int)($_GET['token'] ?? 0);
    $cancel = (int)($_GET['cancel'] ?? -1);
    http_check($token > 0 && in_array($cancel, [0,1], true), 'query input');
    $check = static function () use ($token, $cancel): void {
        http_check($_GET === ['token'=>(string)$token,'cancel'=>(string)$cancel], 'GET isolation');
        http_check($_POST === ['value'=>'b'.$token], 'POST isolation');
        http_check($_COOKIE === ['probe'=>'c'.$token], 'cookie isolation');
        http_check($_SERVER['HTTP_X_PROBE'] === 'h'.$token && $_SERVER['REQUEST_METHOD'] === 'POST', 'server header isolation');
        http_check($_SERVER['REQUEST_URI'] === "/isekai?token=$token&cancel=$cancel", 'URI isolation');
        http_check(file_get_contents('php://input') === 'value=b'.$token, 'raw body isolation');
    };
    $check();
    http_check(HttpIsekaiState::$token === 0 && !headers_sent(), 'clean request state');
    HttpIsekaiState::$token = $token;
    header('Content-Type: text/plain');
    header('X-Isekai-Token: '.$token);
    http_check(setcookie('probe','r'.$token), 'response cookie');
    ob_start();
    echo 'start:'.$token.'|';
    try {
        http_check(Fiber::suspend('waiting') === 'ready' && $cancel === 0, 'resume ownership');
        $check();
        http_check(HttpIsekaiState::$token === $token && ob_get_contents() === 'start:'.$token.'|', 'private output/static');
        http_response_code(201);
        echo 'end:'.$token;
    } catch (RuntimeException $e) {
        http_check(($cancel === 1 && $e->getMessage() === 'scheduler cancel') || $e->getMessage() === 'scheduler disconnect', 'cancel ownership');
        $check();
        http_check(HttpIsekaiState::$token === $token && ob_get_contents() === 'start:'.$token.'|', 'cancel private output/static');
        ob_clean();
        http_response_code(409);
        echo 'cancel:'.$token;
    }
    ob_end_flush();
}
