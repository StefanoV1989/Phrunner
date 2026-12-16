<?php
declare(strict_types=1);
\Tensekai\Runtime::request(static function ($method,$uri,$body,$headers) use ($app): array {
    ++$GLOBALS['dispatch_count'];
    return [201,[['Content-Type','application/json']],json_encode([$app->value,$method,$uri],JSON_THROW_ON_ERROR)];
});
