<?php
declare(strict_types=1);
use Tensekai\WordPress\Rest;
require_once __DIR__.'/../../experiments/isekai-memory/retired-wordpress-adapter/src/Rest.php';
use Tensekai\WordPress\ResidentLifecycle;
if(getenv('GITHUB_ACTIONS')!=='true'||!isset($tensei_script_input))throw new RuntimeException('CI only');
[$tensekai_method,$tensekai_uri,$tensekai_body,$tensekai_headers]=$tensei_script_input;
// The laboratory transport only allows /probe and /__sandbox/*.
// Map exact diagnostic paths to stock WordPress paths within the fixture.
$tensekai_path=parse_url($tensekai_uri,PHP_URL_PATH);
if(!in_array($tensekai_path,['/probe','/__sandbox/frontend'],true)){http_response_code(404);return true;}
$tensekai_query=parse_url($tensekai_uri,PHP_URL_QUERY)??'';
$tensekai_real_uri='/'.($tensekai_query!==''?'?'.$tensekai_query:'');
$tensekai_server=$_SERVER;
$tensekai_server['REQUEST_METHOD']=$tensekai_method;
$tensekai_server['REQUEST_URI']=$tensekai_real_uri;
$tensekai_server['QUERY_STRING']=$tensekai_query;
$tensekai_server['REQUEST_TIME']=time();
$tensekai_server['REQUEST_TIME_FLOAT']=microtime(true);
$tensekai_cookies=[];
foreach($tensekai_headers as [$tensekai_name,$tensekai_value]){
    $tensekai_name=strtolower($tensekai_name);
    if($tensekai_name==='cookie'){$tensekai_cookies=['present'=>true];continue;}
    if(in_array($tensekai_name,['authorization','x-wp-nonce','range','if-none-match','if-modified-since','x-http-method-override','origin'],true))
        $tensekai_server['HTTP_'.strtoupper(str_replace('-','_',$tensekai_name))]=$tensekai_value;
}
parse_str($tensekai_query,$tensekai_get);
if(!Rest::eligible($tensekai_server,$tensekai_get,$tensekai_cookies,$tensekai_body)){
    http_response_code(501);
    header('Content-Type: text/plain');
    echo 'Classic required before dispatch';
    return true;
}
header('X-Tensekai-Boot: '.$GLOBALS['tensekai_wp_frontend_boot']);
Rest::serve($tensekai_server,$tensekai_get);
return true;
