<?php
function isekai_accel_work(int $seed):int {
    $v=$seed&65535;
    for($i=0;$i<256;$i++){
        $v=(($v*33)^($i+17))&65535;
    }
    return $v;
}
