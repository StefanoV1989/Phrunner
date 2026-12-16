<?php
declare(strict_types=1);
return \Tensekai\Runtime::runOnce(static function (): object {
    ++$GLOBALS['bootstrap_count'];
    return (object)['value'=>'fixture'];
});
