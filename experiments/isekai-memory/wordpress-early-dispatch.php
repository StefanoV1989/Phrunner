<?php
declare(strict_types=1);
use Tensekai\WordPress\Frontend;
if(getenv('GITHUB_ACTIONS')!=='true'||!isset($tensei_script_input))throw new RuntimeException('CI only');
[$method,$uri,$body,$headers]=$tensei_script_input;
$query=parse_url($uri,PHP_URL_QUERY)??'';
$path=parse_url($uri,PHP_URL_PATH);
$root=getenv('TENSEI_APP');
$_SERVER=['REQUEST_METHOD'=>$method,'REQUEST_URI'=>'/'.($query!==''?'?'.$query:''),'QUERY_STRING'=>$query,'HTTP_HOST'=>'127.0.0.1:18080','SERVER_NAME'=>'127.0.0.1','SERVER_PORT'=>18080,'SERVER_PROTOCOL'=>'HTTP/1.1','REMOTE_ADDR'=>'127.0.0.1','SCRIPT_NAME'=>'/index.php','PHP_SELF'=>'/index.php','SCRIPT_FILENAME'=>$root.'/index.php','DOCUMENT_ROOT'=>$root,'REQUEST_TIME'=>time(),'REQUEST_TIME_FLOAT'=>microtime(true)];
$_POST=$_FILES=$_COOKIE=$_REQUEST=[];
foreach($headers as [$name,$value]){
    $name=strtolower($name);
    if($name==='cookie'){$_COOKIE=['present'=>true];continue;}
    if(in_array($name,['authorization','x-wp-nonce','range','if-none-match','if-modified-since'],true))
        $_SERVER['HTTP_'.strtoupper(str_replace('-','_',$name))]=$value;
}
parse_str($query,$_GET);
if(!in_array($path,['/probe','/__sandbox/frontend'],true)||$body!==''||!Frontend::eligible($_SERVER,$_GET,$_POST,$_COOKIE,$_FILES)){
    http_response_code(501);header('Content-Type: text/plain');echo 'Classic required before dispatch';return true;
}
$GLOBALS['tensekai_early_admitted']=true;
header('X-Tensekai-Boot: '.$GLOBALS['tensekai_early_boot']);
// Run the unmodified front controller and complete WordPress bootstrap
// with the real request already installed. No hook replay or source edits.
require $root.'/index.php';
register_shutdown_function(static function(){ $GLOBALS['tensekai_shutdown_sentinel']=true; });
return true;
