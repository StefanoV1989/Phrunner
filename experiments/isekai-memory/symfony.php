<?php
declare(strict_types=1);
use Symfony\Component\HttpFoundation\Request;
if (getenv('GITHUB_ACTIONS') !== 'true' || getenv('SAKER_FIXTURE_DB')==='1') throw new RuntimeException('CI fixture only');
$root=getenv('TENSEI_APP');
require $root.'/vendor/autoload.php';
require $root.'/Kernel.php';
$GLOBALS['tensei_kernel']=new FixtureKernel(bin2hex(random_bytes(8)));
$GLOBALS['tensei_kernel']->boot();
$container=$GLOBALS['tensei_kernel']->getContainer();
$container->get('router')->getMatcher();
$container->get('fixture.unreset');
$container->get('fixture.state');
unset($container,$root);
function tensei_http_dispatch(string $method,string $uri,string $body,array $headers):array{
    $server=['SERVER_PROTOCOL'=>'HTTP/1.1','SERVER_NAME'=>'localhost','SERVER_PORT'=>80,'HTTP_HOST'=>'localhost','REMOTE_ADDR'=>'127.0.0.1'];
    $cookies=[];$form=[];
    foreach($headers as [$name,$value]){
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
    $kernel=$GLOBALS['tensei_kernel'];
    $response=$kernel->handle($request);
    $kernel->terminate($request,$response);
    $content=$response->getContent();
    if(!is_string($content))throw new RuntimeException('Streaming unsupported');
    $out=[];
    foreach($response->headers->all() as $name=>$values)foreach($values as $value)$out[]=[$name,$value];
    return [$response->getStatusCode(),$out,$content];
}
