<?php
declare(strict_types=1);
// PHP built-in HTTP server differential only: real SAPI, original WP template
// loader at global scope. This is not a production server entrypoint.
use Tensekai\WordPress\Frontend;
use Tensekai\WordPress\ResidentLifecycle;
if(getenv('GITHUB_ACTIONS')!=='true'||PHP_SAPI!=='cli-server')throw new RuntimeException('CI only');
require __DIR__.'/../../experiments/isekai-memory/retired-wordpress-adapter/src/Frontend.php';
require __DIR__.'/../../experiments/isekai-memory/retired-wordpress-adapter/src/ResidentLifecycle.php';
$root=getenv('TENSEI_APP');
if(!Frontend::eligible($_SERVER,$_GET,$_POST,$_COOKIE,$_FILES))return false;
define('TENSEKAI_WORDPRESS_EXPERIMENT',true);
define('WP_USE_THEMES',true);
$GLOBALS['tensekai_request_context']=[$_SERVER,$_GET,$_POST,$_COOKIE,$_FILES];
$_SERVER=Frontend::neutralServer($_SERVER);
$_GET=$_POST=$_COOKIE=$_FILES=$_REQUEST=[];
$level=ob_get_level();
ob_start();
require $root.'/wp-load.php';
if(ob_get_level()!==$level+1||ob_get_contents()!=='')throw new RuntimeException('Unexpected neutral bootstrap output');
ob_end_clean();
ResidentLifecycle::seal();
Frontend::begin(...$GLOBALS['tensekai_request_context']);
unset($GLOBALS['tensekai_request_context']);
try {
    wp();
    require ABSPATH.WPINC.'/template-loader.php';
} finally {
    ResidentLifecycle::end();
}
