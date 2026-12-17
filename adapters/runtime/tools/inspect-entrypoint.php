<?php
declare(strict_types=1);

use Tensekai\Tooling\EntrypointInspector;

require __DIR__.'/EntrypointInspector.php';

// Only source bytes flow into the tokenizer. There is no eval, include of
// the input, or invocation of discovered callbacks.
$source = stream_get_contents(STDIN, EntrypointInspector::MAX_BYTES + 1);
if (($argv[1] ?? '') === '--neutral-plan') {
    echo json_encode(is_string($source) ? EntrypointInspector::neutralPlan($source) : null, JSON_THROW_ON_ERROR), "\n";
} else {
    echo (is_string($source) ? EntrypointInspector::inspect($source) : 'classic'), "\n";
}
