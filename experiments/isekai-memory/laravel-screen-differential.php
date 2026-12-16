<?php
declare(strict_types=1);
require $argv[1].'/vendor/autoload.php';
use Illuminate\Container\Container;
use Illuminate\Pipeline\Pipeline;
use Illuminate\Routing\Router;
use Illuminate\Events\Dispatcher;
class ScreenPipe {
    public function handle($value, $next, ...$params) { return $next($value.'|'.implode(',', $params)); }
}
class ScreenDependency {}
class ScreenPipeProbe extends Pipeline {
    public function parse($value) { return $this->parsePipeString($value); }
}
$c=new Container;
$events=[];
$c->bind('target',ScreenDependency::class);
$c->alias('target','alias1');
$c->alias('alias1','alias2');
$c->beforeResolving(function($abstract) use (&$events) { $events[]=['before',$abstract]; });
$c->resolving(ScreenDependency::class,function($o)use(&$events){$events[]=['resolved',get_class($o)];});
$c->afterResolving(ScreenDependency::class,function($o)use(&$events){$events[]=['after',get_class($o)];});
$result=[];
$result[]=[$c->getAlias('target'),$c->getAlias('alias2'),get_class($c->make('alias2')),$events];
$c->instance('target',new ScreenDependency);
$result[]=[$c->make('alias2')===$c->make('target'),$events];
$p=new ScreenPipeProbe($c);
foreach(['','foo','foo:','foo:a,b','foo:a:b','foo:,','foo:0','foo::'] as $value)$result[]=$p->parse($value);
foreach([[],[ScreenPipe::class],[ScreenPipe::class.':a,b',ScreenPipe::class], [fn($v,$next)=>$next($v.'|closure'),new ScreenPipe]] as $pipes){
    $result[]=(new Pipeline($c))->send('start')->through($pipes)->then(fn($v)=>$v.'|end');
}
$r=new Router(new Dispatcher($c),$c);
$r->aliasMiddleware('screen',ScreenPipe::class);
$r->middlewareGroup('group',['screen','screen:a,b']);
foreach([[[],[]],[[],['screen']],[['screen'],[]],[['group'],[]],[['screen','screen:a'],['screen']],[['screen','screen:a'],['screen:a']]] as [$mw,$excluded])$result[]=$r->resolveMiddleware($mw,$excluded);
echo serialize($result);
