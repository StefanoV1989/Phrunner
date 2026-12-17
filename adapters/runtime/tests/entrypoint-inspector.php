<?php
declare(strict_types=1);

use Tensekai\Tooling\EntrypointInspector as Inspector;

require __DIR__.'/../tools/EntrypointInspector.php';
if (!function_exists('token_get_all')) {
    throw new RuntimeException('Tokenizer extension is required for this gate');
}

$marker = tempnam(sys_get_temp_dir(), 'tensekai-observer-');
unlink($marker);
$file = var_export($marker, true);
$combined = '<?php declare(strict_types=1); \Tensekai\Runtime::run('
    .'static function () {file_put_contents('.$file.', "unwanted");},'
    .'static function ($app) {return [200, [], "text } \x7b {$app}"];});';
$split = '<?php $app = \Tensekai\Runtime::runOnce(static function () {return new stdClass;});'
    .'\Tensekai\Runtime::request(static function () use ($app): array {return [200, [], "ok"];});';
$cases = [
    'combined declaration' => [$combined, 'combined-candidate'],
    'split declaration' => [$split, 'split-candidate'],
    'plain script' => ['<?php echo "classic";', 'classic'],
    'comment lookalike' => ['<?php /* '.substr($combined, 6).' */', 'classic'],
    'string lookalike' => ['<?php $data='.var_export($combined,true).';', 'classic'],
    'conditional registration' => ['<?php if (false) { '.substr($split,6).' }','classic'],
    'unqualified class' => [str_replace('\Tensekai\Runtime', 'Runtime', $split), 'classic'],
    'foreign class' => [str_replace('\Tensekai\Runtime', '\Foreign\Runtime', $split), 'classic'],
    'capture mismatch' => [str_replace('use ($app)', 'use ($other)', $split), 'classic'],
    'trailing side effect' => [$combined.'file_put_contents('.$file.', "unwanted");', 'classic'],
    'top-level include' => [str_replace('<?php ', '<?php require "other.php"; ', $split), 'classic'],
    'missing request registration' => [explode(';\Tensekai\Runtime::request', $split, 2)[0].';', 'classic'],
    'invalid syntax' => [substr($split, 0, -5), 'classic'],
    'oversized source' => [$combined.str_repeat(' ',Inspector::MAX_BYTES), 'classic'],
];
try {
    foreach ($cases as $name => [$source,$expected]) {
        $actual = Inspector::inspect($source);
        if ($actual !== $expected) {
            throw new RuntimeException("$name: expected $expected, got $actual");
        }
        clearstatcache(true,$marker);
        if (file_exists($marker)) {
            throw new RuntimeException("$name: application code ran during inspection");
        }
    }
} finally {
    if (file_exists($marker)) {
        unlink($marker);
    }
}
echo 'TENSEKAI_STATIC_ENTRYPOINT_INSPECTION_OK cases='.count($cases)."\n";
