<?php
declare(strict_types=1);
// CI-only anonymous, qualified fixture. No public deployment entrypoint.
use Tensekai\WordPress\ResidentLifecycle;
if(getenv('GITHUB_ACTIONS')!=='true')throw new RuntimeException('CI only');
define('TENSEKAI_WORDPRESS_EXPERIMENT',true);
define('WP_USE_THEMES',true);
$_SERVER=['REQUEST_METHOD'=>'GET','REQUEST_URI'=>'/','QUERY_STRING'=>'','HTTP_HOST'=>'127.0.0.1:18080','SERVER_NAME'=>'127.0.0.1','SERVER_PORT'=>18080,'SERVER_PROTOCOL'=>'HTTP/1.1','REMOTE_ADDR'=>'127.0.0.1','SCRIPT_NAME'=>'/index.php','PHP_SELF'=>'/index.php','SCRIPT_FILENAME'=>getenv('TENSEI_APP').'/index.php','DOCUMENT_ROOT'=>getenv('TENSEI_APP'),'REQUEST_TIME'=>time(),'REQUEST_TIME_FLOAT'=>microtime(true)];
$_GET=$_POST=$_COOKIE=$_FILES=$_REQUEST=[];
require __DIR__.'/../../experiments/isekai-memory/retired-wordpress-adapter/src/ResidentLifecycle.php';
require __DIR__.'/../../experiments/isekai-memory/retired-wordpress-adapter/src/Frontend.php';
require getenv('TENSEI_APP').'/wp-load.php';
$GLOBALS['tensekai_wp_frontend_boot']=bin2hex(random_bytes(12));
ResidentLifecycle::seal();
// Existing gateway records a function name at seal, even in script mode.
function tensei_http_dispatch():array{throw new LogicException('Use global-scope script dispatch');}
