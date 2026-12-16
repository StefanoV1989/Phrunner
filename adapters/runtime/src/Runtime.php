<?php
declare(strict_types=1);
namespace Tensekai;

/** Experimental, framework-free buffered HTTP lifecycle. */
final class Runtime
{
    private mixed $application;
    private \Closure $handler;

    private function __construct(callable $bootstrap, callable $handler)
    {
        $this->application = $bootstrap();
        $this->handler = \Closure::fromCallable($handler);
    }

    public static function boot(callable $bootstrap, callable $handler): self
    {
        return new self($bootstrap, $handler);
    }

    /** Return status, ordered header pairs and body. No fallback after dispatch. */
    public function dispatch(string $method, string $uri, string $body, array $headers): array
    {
        $response = ($this->handler)($this->application, $method, $uri, $body, $headers);
        if (!is_array($response) || count($response) !== 3 ||
            !is_int($response[0] ?? null) || $response[0] < 200 || $response[0] > 599 ||
            !is_array($response[1] ?? null) || !is_string($response[2] ?? null)) {
            throw new \UnexpectedValueException('Invalid buffered HTTP response');
        }
        foreach ($response[1] as $pair) {
            if (!is_array($pair) || count($pair) !== 2 ||
                !is_string($pair[0] ?? null) || !is_string($pair[1] ?? null) ||
                !preg_match("/^[!#$%&'*+.^_~0-9A-Za-z\x60|-]+$/D", $pair[0]) ||
                strpbrk($pair[1], "\r\n\0") !== false ||
                in_array(strtolower($pair[0]), ['connection','transfer-encoding','content-length'], true)) {
                throw new \UnexpectedValueException('Invalid buffered HTTP header');
            }
        }
        return $response;
    }

    /** Native entrypoint availability is not equivalent to registration eligibility. */
    private static function nativeApi(): ?array
    {
        foreach ([['tensekai_once','tensekai_request'],['phrunner_run_once','phrunner_on_request']] as [$once,$request]) {
            if (function_exists($once) && function_exists($request) &&
                (new \ReflectionFunction($once))->isInternal() &&
                (new \ReflectionFunction($request))->isInternal()) {
                return [$once,$request];
            }
        }
        return null;
    }

    /** Mode is trusted deployment configuration, never an HTTP request header.
     * Default is ordinary PHP. Explicit ISEKAI requires native registration.
     * Legacy names are an internal transitional ABI, not public aliases.
     */
    public static function run(callable $bootstrap, callable $handler, ?string $mode = null): void
    {
        $mode ??= getenv('TENSEKAI_RUNTIME_MODE') ?: 'classic';
        if ($mode === 'isekai') {
            $api = self::nativeApi();
            if ($api === null) throw new \RuntimeException('ISEKAI registration API unavailable');
            [$once,$request] = $api;
            $runtime = $once(static fn()=>self::boot($bootstrap,$handler));
            $request(static fn()=> $runtime->emit(), true);
            return;
        }
        if ($mode !== 'classic') throw new \InvalidArgumentException('Unknown runtime mode');
        self::boot($bootstrap,$handler)->emit();
    }

    private function emit(): void
    {
        $headers = [];
        foreach ($_SERVER as $key=>$value) {
            if (is_string($value) && str_starts_with($key,'HTTP_')) {
                $headers[] = [str_replace('_','-',substr($key,5)),$value];
            } elseif (is_string($value) && in_array($key,['CONTENT_TYPE','CONTENT_LENGTH'],true)) {
                $headers[] = [str_replace('_','-',$key),$value];
            }
        }
        [$status,$headers,$body] = $this->dispatch(
            (string)($_SERVER['REQUEST_METHOD'] ?? 'GET'),
            (string)($_SERVER['REQUEST_URI'] ?? '/'),
            (string)file_get_contents('php://input'), $headers
        );
        if (headers_sent()) throw new \RuntimeException('Headers already sent');
        http_response_code($status);
        foreach ($headers as [$name,$value]) header($name.': '.$value,false);
        if (($_SERVER['REQUEST_METHOD'] ?? 'GET') !== 'HEAD' && !in_array($status,[204,304],true)) echo $body;
    }
}
