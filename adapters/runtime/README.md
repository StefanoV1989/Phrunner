# Tensekai PHP runtime facade (experimental)

Framework-free optional Composer package, not published or production qualified. Same business handler in Classic or ISEKAI. In Classic no native functions or server-specific code required. Use trusted deployment configuration `TENSEKAI_RUNTIME_MODE=isekai` only with a qualified server registration context; otherwise omit it (Classic). Explicit ISEKAI fails closed if the native API is absent; never catch and replay a dispatched request. The transitional internal phrunner ABI is accepted, pending the coordinated native rename. Ordinary unmodified PHP does not require this package.

```php
require __DIR__.'/vendor/autoload.php';
\Tensekai\Runtime::run(
    static fn()=>['service'=>'example'],
    static fn($app,$method,$uri,$body,$headers)=>[
        200,[['Content-Type','application/json']],
        json_encode(['service'=>$app['service']],JSON_THROW_ON_ERROR)
    ]
);
```

Buffered status/header/body subset only; no streaming, upload, arbitrary RSHUTDOWN or security guarantees implied. The experimental HTTP snapshot gateway exercises boot()/dispatch() directly; qualification of run() with the production native registration ABI is a distinct integration gate. All business logic stays outside the runtime. No PHP framework dependency.
