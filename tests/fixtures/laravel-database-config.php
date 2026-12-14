<?php
declare(strict_types=1);

// Disposable benchmark only. The app does not use persistent PDO handles.
return [
    'default'=>'mysql',
    'connections'=>[
        'mysql'=>[
            'driver'=>'mysql',
            'host'=>'127.0.0.1','port'=>13306,
            'database'=>'phrunner_ci','username'=>'phrunner_ci',
            'password'=>'phrunner-ci-test-only',
            'unix_socket'=>'','charset'=>'utf8mb4','collation'=>'utf8mb4_unicode_ci',
            'prefix'=>'','strict'=>true,
            'options'=>[
                PDO::ATTR_PERSISTENT=>false,
                PDO::ATTR_EMULATE_PREPARES=>false,
                PDO::ATTR_STRINGIFY_FETCHES=>false,
            ],
        ],
    ],
];
