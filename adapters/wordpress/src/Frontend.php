<?php
declare(strict_types=1);
namespace Tensekai\WordPress;

/**
 * Candidate for an explicitly qualified, read-only anonymous frontend.
 * This class never admits an installation or pretends to emulate all hooks.
 * The original WP template-loader must be included at global scope by the caller.
 */
final class Frontend
{
    public static function eligible(array $server,array $get,array $post,array $cookies,array $files): bool
    {
        // Conservative diagnostic subset. Real production admission must also
        // verify the exact qualified site generation before dispatch.
        if(($server['REQUEST_METHOD']??'')!=='GET'||$post!==[]||$cookies!==[]||$files!==[]
            ||isset($server['HTTP_AUTHORIZATION'],$server['PHP_AUTH_USER'])
            ||isset($server['HTTP_X_WP_NONCE'])||isset($server['HTTP_RANGE']))return false;
        if(isset($server['HTTP_AUTHORIZATION'])||isset($server['PHP_AUTH_USER']))return false;
        $uri=$server['REQUEST_URI']??'';
        if(!is_string($uri)||parse_url($uri,PHP_URL_PATH)!=='/')return false;
        foreach($get as $key=>$value){
            if(!in_array($key,['s','p','paged'],true)||!is_string($value))return false;
            if($key!=='s' && !ctype_digit($value))return false;
        }
        return true;
    }

    public static function neutralServer(array $server): array
    {
        // Deployment host/scheme/script metadata is operator-owned and fixed
        // in the fixture; do not carry client headers, auth, query or identity.
        $out=[];
        foreach(['SERVER_NAME','SERVER_PORT','SERVER_PROTOCOL','DOCUMENT_ROOT','SCRIPT_FILENAME','SCRIPT_NAME','PHP_SELF','HTTP_HOST','HTTPS'] as $key)
            if(isset($server[$key]))$out[$key]=$server[$key];
        $out['REQUEST_METHOD']='GET';
        $out['REQUEST_URI']='/';
        $out['QUERY_STRING']='';
        $out['REQUEST_TIME']=time();
        $out['REQUEST_TIME_FLOAT']=microtime(true);
        return $out;
    }

    /** Call only after neutral stock wp-load has completed and the DB was sealed. */
    public static function begin(array $server,array $get,array $post,array $cookies,array $files): void
    {
        if(!self::eligible($server,$get,$post,$cookies,$files))throw new \RuntimeException('Request requires Classic before dispatch');
        $_SERVER=$server;$_GET=$get;$_POST=$post;$_COOKIE=$cookies;$_FILES=$files;
        $_REQUEST=[];
        wp_magic_quotes();
        ResidentLifecycle::begin();
        unset($GLOBALS['current_user']);
        // Query, rewrite and request globals are independently reset by
        // ISEKAI. For the PHP-only differential we explicitly initialize
        // the request-dependent current user. Do NOT replay arbitrary init
        // hooks or pretend that neutral boot equals stock bootstrap.
        wp_get_current_user();
    }
}
