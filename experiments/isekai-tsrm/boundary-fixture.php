<?php
final class IsekaiBoundaryTarget { public int $first=11; public int $second=23; }
$state=saker_run_once(static function():array {
    $key=new stdClass();
    $map=new WeakMap();
    $map[$key]=['neutral'=>true];
    return [
        'boot'=>bin2hex(random_bytes(12)),
        'key'=>$key,
        'map'=>$map,
        'empty'=>new WeakMap(),
        'property'=>new ReflectionProperty(IsekaiBoundaryTarget::class,'first'),
    ];
});
saker_on_request(static function() use($state):void {
    if($state['property']->getName()!=='first'||
       count($state['map'])!==1||$state['map'][$state['key']]!==['neutral'=>true]||
       count($state['empty'])!==0)throw new LogicException('previous request leaked into resident state');
    $mode=$_GET['mutate']??'none';
    switch($mode){
        case 'reflection':
            $state['property']->__construct(IsekaiBoundaryTarget::class,'second');
            if($state['property']->getName()!=='second')throw new LogicException('probe did not mutate metadata');
            break;
        case 'weakmap-value':
            $state['map'][$state['key']]=['private'=>123];
            break;
        case 'weakmap-insert':
            $state['empty'][$state['key']]=123;
            break;
        case 'handler':
            set_error_handler(static fn()=>true);
            set_error_handler(static fn()=>false);
            break;
        case 'none':break;
        default:throw new LogicException('unknown probe');
    }
    header('Content-Type: application/json');
    echo json_encode(['boot'=>$state['boot'],'mode'=>$mode],JSON_THROW_ON_ERROR);
},true);
