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
cases=['/?rest_route=/wp/v2/posts&per_page=3&_fields=id,title','/?rest_route=/wp/v2/posts/'+str(ids[0])+'&_fields=id,title','/?rest_route=/wp/v2/posts&context=edit','/?rest_route=/wp/v2/posts&per_page=0','/?rest_route=/wp/v2/tensekai-missing']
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
                    result[uri]=dict(status=r.status,content_type=r.getheader('Content-Type'),location=r.getheader('Location'),body_hash=hashlib.sha256(body).hexdigest(),body=body.decode(errors='replace'),rest_headers={k:r.getheader(k) for k in ('X-WP-Total','X-WP-TotalPages','X-Robots-Tag','X-Content-Type-Options','Access-Control-Expose-Headers','Access-Control-Allow-Headers','Link')})
                finally:conn.close()
        finally:
            if p.poll() is None:p.terminate()
            try:p.wait(timeout=15)
            except sp.TimeoutExpired:p.kill();p.wait();raise
    (out/(label+'.json')).write_text(json.dumps(result,indent=2))
    return result
stock=serve('stock-rest',False,cases)
assert [stock[u]['status'] for u in cases]==[200,200,401,400,404],[(u,stock[u]['status']) for u in cases]
for u in cases:
    assert stock[u]['content_type'].startswith('application/json')
    json.loads(stock[u]['body'])
(out/'native-reference.json').write_text(json.dumps(stock,indent=2))
print('TENSEKAI_WP_REST_REFERENCE_READY',flush=True)
