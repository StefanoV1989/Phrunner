<?php
declare(strict_types=1);
use Tensekai\WordPress\Frontend;
use Tensekai\WordPress\ResidentLifecycle;
if(getenv('GITHUB_ACTIONS')!=='true'||!isset($tensei_script_input))throw new RuntimeException('CI only');
[$tensekai_method,$tensekai_uri,$tensekai_body,$tensekai_headers]=$tensei_script_input;
// The laboratory transport only allows /probe and /__sandbox/*.
// Map exact diagnostic paths to stock WordPress paths within the fixture.
$tensekai_path=parse_url($tensekai_uri,PHP_URL_PATH);
if(!in_array($tensekai_path,['/probe','/__sandbox/frontend'],true))return [404,[],''];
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
    if(in_array($tensekai_name,['authorization','x-wp-nonce','range','if-none-match','if-modified-since'],true))
        $tensekai_server['HTTP_'.strtoupper(str_replace('-','_',$tensekai_name))]=$tensekai_value;
}
parse_str($tensekai_query,$tensekai_get);
if($tensekai_body!==''||!Frontend::eligible($tensekai_server,$tensekai_get,[],$tensekai_cookies,[]))
    return [501,[['Content-Type','text/plain']],'Classic required before dispatch'];
$tensekai_level=ob_get_level();
ob_start();
try{
    Frontend::begin($tensekai_server,$tensekai_get,[],[],[]);
    try{
        wp();
        require ABSPATH.WPINC.'/template-loader.php';
        // Deliberately no synthetic re-execution of init or shutdown hooks.
        // Full shutdown semantics remain a separate certification gate.
    }finally{ResidentLifecycle::end();}
    if(ob_get_level()!==$tensekai_level+1||headers_sent())throw new RuntimeException('Unsupported output lifecycle');
    $tensekai_output=ob_get_clean();
}catch(Throwable $e){
    while(ob_get_level()>$tensekai_level)ob_end_clean();
    throw $e;
}
$tensekai_status=http_response_code();
$tensekai_response_headers=[];
foreach(headers_list() as $tensekai_line){
    [$tensekai_name,$tensekai_value]=explode(':',$tensekai_line,2);
    $tensekai_response_headers[]=[$tensekai_name,ltrim($tensekai_value)];
}
$tensekai_response_headers[]=['X-Tensekai-Boot',$GLOBALS['tensekai_wp_frontend_boot']];
return [$tensekai_status,$tensekai_response_headers,$tensekai_output];
