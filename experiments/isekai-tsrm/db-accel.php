<?php
// Separate shared code file for actual OPcache cache-hit and JIT readback.
function isekai_db_accel_sample(int $seed):array{
    $sum=0;
    for($i=0;$i<40;$i++)$sum+=isekai_accel_work($seed+$i);
    $s=opcache_get_status(false);
    if(!is_array($s)||!$s['opcache_enabled']||$s['restart_pending']||$s['restart_in_progress']||
        !opcache_is_script_cached(__DIR__.'/work.php'))throw new LogicException('database accelerator unhealthy');
    return ['sum'=>$sum,'jit'=>$s['jit'],'hits'=>$s['opcache_statistics']['hits'],
        'scripts'=>$s['opcache_statistics']['num_cached_scripts']];
}
