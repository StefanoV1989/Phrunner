# Experimental persistent application callbacks

Preferred configuration: `[php]` with `persistent = true`, exactly one approved `/index.php`, and a private regular `.phrunner-generation` file at the application root. The existing public/index.php is evaluated once per Zend worker generation. Two native functions are present before Composer only in this mode:

- `phrunner_run_once(callable)`: executes a bootstrap closure during index evaluation and returns the value. Capture that value in the request closure. Several bootstrap blocks are allowed; this is not a global memoization function.
- `phrunner_on_request(callable)`: register exactly one request closure during index evaluation. Calling either native function after bootstrap is rejected. The runtime calls the closure with an array containing method, uri, query, cookie, body and server. It must return an array with integer status, list of header strings and string body.

For PHP-FPM/Apache/PHrunner classic, include [the portable helper](../compat/phrunner.php) before these calls. It performs bootstrap and response handling once per normal request. No extra entrypoint required. The historical `persistent_bootstrap` setting and `PHRUNNER_EXPERIMENTAL_PERSISTENT_BOOTSTRAP` environment variable remain solely for benchmark reproduction, mutually exclusive with `persistent = true`.

This is not a general SAPI request or snapshot of arbitrary PHP objects. Each worker owns its Zend context. The adapter owns scoped application state, authentication, database rollback/disconnect, globals and buffered output. php://input, native SAPI uploads/sessions, streaming/flush, arbitrary exit, per-request shutdown functions and arbitrary mutable singleton isolation are not supported. Callback exceptions/invalid results force recycle; Zend bailout aborts the process. Worker generations recycle after 10,000 callbacks or marker replacement. Marker replacement does not guarantee new cached code; restart entire process for deployments. Do not expose to the Internet or host untrusted PHP. Classic remains unchanged and default. No production-ready claim.

## Placement of code

Only worker-stable initialization belongs in the bootstrap closure. Every request-dependent operation, including request construction, routing, dispatch and cleanup after routing, belongs in the request closure. Use finally for cleanup on failure. Native PHP function and class definitions already loaded into a persistent Zend request cannot be replaced transparently. Classic mode preserves ordinary request startup/shutdown and timestamp-based source updates; for persistent mode restart the instance on deployment. Do not describe persistent isolation as equivalent to FPM.

For a precise distinction between no-recompile source deployment, worker recycling and process-generation replacement, see [hot deployment](HOT-DEPLOY.md). Adding callback functions in a classic deployment does not automatically activate persistent runtime mode; the startup configuration must change.
