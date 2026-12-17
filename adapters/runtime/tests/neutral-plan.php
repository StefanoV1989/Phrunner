<?php
declare(strict_types=1);

use Tensekai\Tooling\EntrypointInspector;

require __DIR__.'/../tools/EntrypointInspector.php';

function fail_unless(bool $ok, string $case): void {
    if (!$ok) {
        throw new RuntimeException("neutral plan failed: ".$case);
    }
}
function combined(string $value): string {
    return '<?php \Tensekai\Runtime::run(static function(){return '.$value.';}, static function($state){});';
}
$static = combined("['hi', 17, [true, false, null, []],]");
fail_unless(EntrypointInspector::neutralPlan($static) === [
    'schema'=>1, 'shape'=>'combined-candidate', 'state'=>['hi',17,[true,false,null,[]]],
], 'nested literal list');
$split = <<<'PHP'
<?php declare(strict_types=1);
$app = \Tensekai\Runtime::runOnce(static function(): array {return ['ok'];});
\Tensekai\Runtime::request(static function() use ($app){ throw new \LogicException('not executed'); });
PHP;
fail_unless(EntrypointInspector::neutralPlan($split) === [
    'schema'=>1, 'shape'=>'split-candidate', 'state'=>['ok'],
], 'same-file split and unexecuted handler');
fail_unless(EntrypointInspector::neutralPlan(combined("null")) === [
    'schema'=>1, 'shape'=>'combined-candidate', 'state'=>null,
], 'null value distinct from refusal');

foreach ([
    'getenv("APP_ENV")', '\\time()', '$GLOBALS["key"]', '$_SERVER',
    "['key'=>true]", '[...[]]', '[1+2]', '01', '1_000', '0x10', '1e3',
    '1000000000', '"$state"', 'new stdClass()', '__FILE__', 'include "input.php"',
    str_repeat('[',8).'0'.str_repeat(']',8), '['.implode(',',array_fill(0,129, '0')).']',
] as $value) {
    fail_unless(EntrypointInspector::neutralPlan(combined($value)) === null, 'refuse '.$value);
}
$path = tempnam(sys_get_temp_dir(),'tensekai-neutral-');
if ($path === false) {
    throw new RuntimeException('temp path unavailable');
}
unlink($path);
$source = '<?php \Tensekai\Runtime::run(static function(){file_put_contents('
    .var_export($path,true).',"never"); return [];}, static function(){});';
fail_unless(EntrypointInspector::inspect($source) === 'combined-candidate', 'structural inspection remains advisory');
fail_unless(EntrypointInspector::neutralPlan($source) === null && !file_exists($path), 'never execute side effects');
echo "TENSEKAI_NEUTRAL_LITERAL_PLAN_OK\n";
