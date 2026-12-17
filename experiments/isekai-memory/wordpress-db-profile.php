<?php
declare(strict_types=1);
use Tensekai\WordPress\ResidentLifecycle;
if(getenv('GITHUB_ACTIONS')!=='true')throw new RuntimeException('CI only');
define('TENSEKAI_WORDPRESS_EXPERIMENT',true);
$_SERVER=['REQUEST_METHOD'=>'GET','REQUEST_URI'=>'/','HTTP_HOST'=>'127.0.0.1:18080','SERVER_NAME'=>'127.0.0.1','SERVER_PORT'=>18080,'SERVER_PROTOCOL'=>'HTTP/1.1','REMOTE_ADDR'=>'127.0.0.1','SCRIPT_NAME'=>'/index.php','PHP_SELF'=>'/index.php','REQUEST_TIME'=>time(),'REQUEST_TIME_FLOAT'=>microtime(true)];
$_GET=$_POST=$_COOKIE=$_FILES=$_REQUEST=[];
require getenv('TENSEI_APP').'/wp-load.php';
require __DIR__.'/../../experiments/isekai-memory/retired-wordpress-adapter/src/ResidentLifecycle.php';
$GLOBALS['tensekai_wp_boot']=bin2hex(random_bytes(12));
ResidentLifecycle::seal();
function tensei_http_dispatch(string $method,string $uri,string $body,array $headers):array{
    // CI fixture, never used as a public WordPress HTTP front controller.
    // Real query/permission APIs and real DB; no synthetic user authorization.
    if($method!=='GET')return [405,[['Allow','GET']],''];
    $path=parse_url($uri,PHP_URL_PATH);
    if(!in_array($path,['/probe','/__sandbox/canary','/__jit'],true))return [404,[],''];
    parse_str(parse_url($uri,PHP_URL_QUERY)??'',$_GET);
    $_SERVER['REQUEST_URI']=$uri;
    $_SERVER['REQUEST_TIME']=time();
    $_SERVER['REQUEST_TIME_FLOAT']=microtime(true);
    $_POST=$_FILES=$_COOKIE=[];
    foreach($headers as [$name,$value]){
        if(strtolower($name)==='cookie')foreach(explode(';',$value) as $part){
            $kv=explode('=',trim($part),2);
            if(count($kv)===2)$_COOKIE[$kv[0]]=rawurldecode($kv[1]);
        }
    }
    $_REQUEST=$_GET;
    wp_magic_quotes();
    $start=hrtime(true);
    ResidentLifecycle::begin();
    $connect=hrtime(true)-$start;
    try {
        if($path==='/__jit'){
            $op=opcache_get_status(false);
            $result=['opcache'=>$op['opcache_enabled']??false,'jit'=>$op['jit']??[]];
        }else{
            global $wpdb;
            unset($GLOBALS['current_user']);
            $uid=get_current_user_id();
            $edit=current_user_can('edit_posts');
            $query=new WP_Query(['post_type'=>'post','post_status'=>'publish','s'=>'TensekaiFixture','posts_per_page'=>3,'orderby'=>'ID','order'=>'ASC','no_found_rows'=>true,'ignore_sticky_posts'=>true]);
            $titles=array_map(static fn($p)=>$p->post_title,$query->posts);
            if(count($titles)!==3 || $wpdb->last_error!=='')throw new RuntimeException('WordPress query failed');
            if($path==='/probe'){
                if($uid!==0||$edit)throw new RuntimeException('Benchmark must be anonymous');
                $result=['titles'=>$titles,'user'=>0];
            }else{
                static $previous=null;
                $marker=$_GET['dirty']??null;
                $result=['boot'=>$GLOBALS['tensekai_wp_boot'],'user'=>$uid,'edit'=>$edit,'previous'=>$previous,
                    'global'=>$GLOBALS['tensekai_fixture_marker']??null,'cache'=>wp_cache_get('marker','tensekai_fixture'),
                    'hook'=>has_filter('tensekai_fixture_marker'),'sql'=>$wpdb->get_var('SELECT @tensekai_marker'),
                    'rows'=>(int)$wpdb->get_var('SELECT COUNT(*) FROM tensekai_wp_probe'),'titles'=>$titles];
                if($marker!==null){
                    $previous=$marker;$GLOBALS['tensekai_fixture_marker']=$marker;
                    wp_cache_set('marker',$marker,'tensekai_fixture');
                    add_filter('tensekai_fixture_marker',static fn()=>$marker);
                    foreach(["SET @tensekai_marker='dirty'","START TRANSACTION",$wpdb->prepare('INSERT INTO tensekai_wp_probe (token) VALUES (%s)',$marker)] as $sql)
                        if($wpdb->query($sql)===false)throw new RuntimeException('Dirty canary SQL failed');
                }
            }
        }
        $response=[200,[['Content-Type','application/json']],json_encode($result,JSON_THROW_ON_ERROR|JSON_UNESCAPED_SLASHES)];
    } finally {
        $start=hrtime(true);
        ResidentLifecycle::end();
        $cleanup=hrtime(true)-$start;
    }
    // Diagnostic only: existing generic PHP timing tuple, not Symfony timings.
    if(getenv('TENSEI_DETAIL')==='1')$response[]=[$connect,$cleanup,0];
    return $response;
}
