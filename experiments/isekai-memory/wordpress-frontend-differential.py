#!/usr/bin/env python3
"""Actual WordPress frontend HTTP semantic differential (not native ISEKAI timing)."""
import hashlib,http.client,json,os,pathlib,signal,subprocess as sp,sys,time
php,app,out=map(lambda x:pathlib.Path(x).resolve(),sys.argv[1:])
assert os.environ.get('GITHUB_ACTIONS')=='true'
out.mkdir(parents=True,exist_ok=True)
here=pathlib.Path(__file__).resolve().parent
theme=app/'wp-content/themes/tensekai-ci'
theme.mkdir()
(theme/'style.css').write_text('/*\nTheme Name: Tensekai CI fixture\nVersion: 1.0\n*/\n')
(theme/'functions.php').write_text("""<?php
// Deterministic fixture theme: no query-dependent work during bootstrap.
add_action('wp',static function(){ $GLOBALS['tensekai_theme_request']=get_search_query(false); });
""")
(theme/'index.php').write_text("""<?php
echo '<!doctype html><html><body>';
echo '<h1>'.esc_html(get_bloginfo('name')).'</h1>';
echo '<div id="query">'.esc_html(get_search_query(false)).'</div>';
echo '<div id="theme">'.esc_html($GLOBALS['tensekai_theme_request']??'').'</div>';
echo '<div id="init">'.esc_html($GLOBALS['tensekai_init_request']??'').'</div>';
echo '<div id="user">'.(int)get_current_user_id().'</div>';
while(have_posts()){the_post();echo '<article><h2>'.esc_html(get_the_title()).'</h2>'.wp_kses_post(get_the_content()).'</article>';}
echo '</body></html>';
""")
setup=app.parent/'setup-frontend.php'
setup.write_text("""<?php
$_SERVER['HTTP_HOST']='127.0.0.1:18080';
$_SERVER['REQUEST_URI']='/';
require $argv[1].'/wp-load.php';
switch_theme('tensekai-ci');
echo json_encode(array_map(static fn($p)=>(int)$p->ID,get_posts(['numberposts'=>3,'s'=>'TensekaiFixture','orderby'=>'ID','order'=>'ASC'])));
""")
try:
    ids=json.loads(sp.check_output([str(php),'-n',str(setup),str(app)],text=True,timeout=60))
finally:setup.unlink(missing_ok=True)
assert len(ids)==3
env=dict(os.environ,PHP_INI_SCAN_DIR='',TENSEI_APP=str(app))
cases=['/','/?s=TensekaiFixture','/?s=NoMatchingResult123','/?p='+str(ids[0]),'/?p=999999']
# Direct script and REST/POST intentionally use stock fallback. Check them
# independently; do not count fallback as resident compatibility.
fallback=['/wp-login.php','/?rest_route=/wp/v2/posts&per_page=3&_fields=id,title']
def serve(label,resident,paths):
    args=[str(php),'-n','-d','display_errors=0','-d','log_errors=1','-d','memory_limit=128M','-S','127.0.0.1:18080','-t',str(app)]
    if resident:args.append(str(here/'wordpress-frontend-router.php'))
    result={}
    with (out/(label+'.log')).open('w') as log:
        p=sp.Popen(args,cwd=app,env=env,stdout=log,stderr=sp.STDOUT)
        try:
            for _ in range(100):
                if p.poll() is not None:raise RuntimeError('PHP HTTP server exited')
                try:
                    conn=http.client.HTTPConnection('127.0.0.1',18080,timeout=3)
                    conn.connect();conn.close();break
                except OSError:time.sleep(.05)
            else:raise RuntimeError('PHP HTTP server not ready')
            for uri in paths:
                conn=http.client.HTTPConnection('127.0.0.1',18080,timeout=30)
                try:
                    conn.request('GET',uri);r=conn.getresponse();body=r.read()
                    # Volatile Date and cookie values excluded from equality.
                    # Do compare actual HTTP status, type, redirect and body
                    # for eligible frontend routes. Fallback login HTML can
                    # contain random nonce fields; only check status/type.
                    result[uri]=dict(status=r.status,content_type=r.getheader('Content-Type'),location=r.getheader('Location'),body_hash=hashlib.sha256(body).hexdigest(),body=body.decode(errors='replace'))
                finally:conn.close()
        finally:
            if p.poll() is None:p.terminate()
            try:p.wait(timeout=15)
            except sp.TimeoutExpired:p.kill();p.wait();raise
    (out/(label+'.json')).write_text(json.dumps(result,indent=2))
    return result
if os.environ.get('TENSEKAI_WP_EARLY_GATE')=='1':
    mu=app/'wp-content/mu-plugins';mu.mkdir(exist_ok=True)
    (mu/'tensekai-ci-early.php').write_text("""<?php
add_action('init',static function(){
    $GLOBALS['tensekai_init_request']=(string)$_SERVER['REQUEST_URI'];
    register_shutdown_function(static function(){
        if(!did_action('wp'))return;
        global $wpdb;
        if($wpdb->query($wpdb->prepare('INSERT INTO tensekai_wp_shutdown (uri) VALUES (%s)',$_SERVER['REQUEST_URI']))!==1)
            throw new RuntimeException('Shutdown audit insert failed');
        echo '<!-- php-shutdown -->';
    });
});
add_action('shutdown',static function(){
    if(did_action('wp'))echo '<!-- wp-shutdown -->';
},20);
""")
    sp.run(['docker','exec','tensekai-wp-ci-db','mysql','-h127.0.0.1','-P13306','-uwordpress','-ptensekai-ci-fixture-only','wordpress','-e','CREATE TABLE tensekai_wp_shutdown (id BIGINT AUTO_INCREMENT PRIMARY KEY, uri VARCHAR(1024) NOT NULL) ENGINE=InnoDB'],check=True)
stock=serve('stock',False,cases+fallback)
if os.environ.get('TENSEKAI_WP_STOCK_ONLY')=='1':
    (out/'native-reference.json').write_text(json.dumps({uri:stock[uri] for uri in cases},indent=2))
    if os.environ.get('TENSEKAI_WP_EARLY_GATE')=='1':
        for uri in cases:
            assert '<!-- wp-shutdown -->' in stock[uri]['body'] and '<!-- php-shutdown -->' in stock[uri]['body']
            assert '<div id="init">'+uri.replace('&','&amp;')+'</div>' in stock[uri]['body'],uri
        sp.run(['docker','exec','tensekai-wp-ci-db','mysql','-h127.0.0.1','-P13306','-uwordpress','-ptensekai-ci-fixture-only','wordpress','-e','TRUNCATE TABLE tensekai_wp_shutdown'],check=True)
    print('TENSEKAI_WP_NATIVE_REFERENCE_READY',flush=True)
    raise SystemExit(0)
late=serve('neutral-late',True,cases+fallback)
def signature(x):return (x['status'],x['content_type'],x['location'],x['body_hash'])
diff={uri:signature(stock[uri])==signature(late[uri]) for uri in cases}
assert stock['/']['status']==200 and 'TensekaiFixture' in stock['/']['body']
assert stock['/?s=TensekaiFixture']['status']==200 and 'TensekaiFixture' in stock['/?s=TensekaiFixture']['body']
assert stock['/?p=999999']['status']==404
assert all(diff.values()),('frontend differential',diff)
for uri in fallback:
    assert late[uri]['status']==stock[uri]['status'] and late[uri]['content_type']==stock[uri]['content_type'],('Classic fallback',uri)
print('TENSEKAI_WP_FRONTEND_DIFFERENTIAL_OK',json.dumps(diff),flush=True)
# Negative control: a legitimate MU plugin depends on the real request at
# init. Full neutral bootstrap must NOT be certified for this generation.
mu=app/'wp-content/mu-plugins';mu.mkdir(exist_ok=True)
plugin=mu/'tensekai-ci-request-sensitive.php'
plugin.write_text("""<?php
add_action('init',static function(){
    $GLOBALS['tensekai_init_request']=(string)($_SERVER['REQUEST_URI']??'');
});
""")
try:
    test=['/?s=TensekaiFixture']
    stock_sensitive=serve('stock-sensitive',False,test)
    late_sensitive=serve('neutral-sensitive',True,test)
    uri=test[0]
    assert stock_sensitive[uri]['status']==200 and late_sensitive[uri]['status']==200
    assert '<div id="init">/?s=TensekaiFixture</div>' in stock_sensitive[uri]['body']
    assert '<div id="init">/</div>' in late_sensitive[uri]['body']
    assert signature(stock_sensitive[uri])!=signature(late_sensitive[uri]),'negative control unexpectedly equivalent'
    print('TENSEKAI_WP_REQUEST_SENSITIVE_PLUGIN_REJECTED: neutral boot is not universally equivalent',flush=True)
finally:plugin.unlink(missing_ok=True)
(out/'summary.json').write_text(json.dumps(dict(eligible=diff,classic_fallback=fallback,request_sensitive_plugin_certified=False,production_certified=False),indent=2))
