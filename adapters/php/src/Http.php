<?php
declare(strict_types=1);
namespace Saker\Callback;

use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Symfony\Component\HttpFoundation\BinaryFileResponse;

/** Bounded stateless HTTP subset. No implicit worker activation or replay. */
final class Http
{
    // Diagnostic only. Keep the request-local measurements empty at
    // every native snapshot boundary. No user data enters these metrics.
    private static bool $phaseProfile = false;
    private static array $phases = [];

    public static function phaseStart(): int
    {
        return self::$phaseProfile ? hrtime(true) : 0;
    }

    public static function phaseEnd(string $name, int $start): void
    {
        if ($start !== 0) self::$phases[$name] = hrtime(true) - $start;
    }

    /** Prefer the public engine API; old native releases remain supported. */
    private static function nativeFunctions(): ?array
    {
        foreach ([['saker_run_once', 'saker_on_request'], ['phrunner_run_once', 'phrunner_on_request']] as [$once, $onRequest]) {
            if (function_exists($once) && function_exists($onRequest)
                && (new \ReflectionFunction($once))->isInternal()
                && (new \ReflectionFunction($onRequest))->isInternal()) {
                return [$once, $onRequest];
            }
        }
        return null;
    }

    public static function available(): bool
    {
        return self::nativeFunctions() !== null;
    }

    public static function nativeWarm(): bool
    {
        return getenv('SAKER_EXPERIMENTAL_FIXED32') === '1' || getenv('ISEKAI_NATIVE_WARM') === '1';
    }

    public static function deferContainer(): bool
    {
        return self::nativeWarm() && getenv('ISEKAI_DEFER_CONTAINER') === '1'
            && getenv('ISEKAI_DEFERRED_CLEANUP') === '1'
            && function_exists('saker_on_clean');
    }

    public static function register(callable $factory, callable $handle, bool $warm, ?callable $clean = null): bool
    {
        $api = self::nativeFunctions();
        if ($api === null) return false;
        [$once, $onRequest] = $api;
        self::$phaseProfile = getenv('ISEKAI_ADAPTER_PHASE_PROFILE') === '1';
        self::$phases = [];
        $resident = $once(static fn() => $warm ? $factory() : null);
        if (self::nativeWarm()) {
            // Fixed32 only admits the native SAPI lifecycle. Retain the same
            // buffered adapter validation and framework cleanup, but emit the
            // validated tuple through the real logical SAPI response.
            $direct = getenv('ISEKAI_NATIVE_HTTP_DIRECT') === '1';
            $onRequest(static function () use ($factory, $handle, $resident, $warm, $direct): void {
                $server = $_SERVER;
                $input = [
                    'method' => (string)($server['REQUEST_METHOD'] ?? 'GET'),
                    'uri' => (string)($server['REQUEST_URI'] ?? '/'),
                    'query' => (string)($server['QUERY_STRING'] ?? ''),
                    'cookie' => (string)($server['HTTP_COOKIE'] ?? ''),
                    'body' => (string)file_get_contents('php://input'),
                    'server' => $server,
                ];
                try {
                    $result = self::dispatch($input, static fn(Request $request) => $handle($warm ? $resident : $factory(), $request), true, $direct);
                } catch (\Throwable $error) {
                    // Do not log messages or request data from application exceptions.
                    error_log('SAKER_NATIVE_ADAPTER_REJECTED phase=dispatch type='.get_class($error));
                    throw $error;
                }
                if (!is_int($result['status']) || $result['status'] < 200 || $result['status'] > 599 ||
                    !is_string($result['body']) || !is_array($result['headers'])) {
                    throw new \RuntimeException('Invalid native callback response');
                }
                foreach ($result['headers'] as $line) {
                    if (!is_string($line) || !str_contains($line, ':') || strpbrk($line, "\r\n\0") !== false) {
                        throw new \RuntimeException('Invalid native callback header');
                    }
                }
                foreach ($result['headers'] as $line) header($line, false);
                http_response_code($result['status']);
                echo $result['body'];
            }, true);
            if ($clean !== null && $warm && self::deferContainer()) {
                saker_on_clean(static function () use ($clean, $resident): void { $clean($resident); });
            }
        } else {
            $onRequest(static function (array $input) use ($factory, $handle, $resident, $warm): array {
                return self::dispatch($input, static fn(Request $request) => $handle($warm ? $resident : $factory(), $request));
            });
        }
        return true;
    }

    public static function dispatch(array $input, callable $handle, bool $nativeSapi = false, bool $direct = false): array
    {
        $phase = self::phaseStart();
        if (self::$phaseProfile) self::$phases = [];
        // Native SAPI may install its own expose_php header before dispatch.
        // The tuple path must still start empty; never accept arbitrary headers.
        $baseline = $nativeSapi ? headers_list() : [];
        if ($nativeSapi && (headers_sent() || ($baseline !== [] &&
            (!(bool)ini_get('expose_php') || $baseline !== ['X-Powered-By: PHP/'.PHP_VERSION])))) {
            error_log('SAKER_NATIVE_ADAPTER_REJECTED phase=initial-sapi-headers');
            throw new \RuntimeException('Unexpected initial SAPI headers');
        }
        $server = $input['server'];
        $server['REQUEST_METHOD'] = $input['method'];
        $server['REQUEST_URI'] = $input['uri'];
        $server['QUERY_STRING'] = $input['query'];
        $server['HTTP_COOKIE'] = $input['cookie'];
        $type = strtolower(trim(explode(';', $server['CONTENT_TYPE'] ?? '')[0]));
        if (str_starts_with($type, 'multipart/')) {
            return ['status'=>501, 'headers'=>['Content-Type: application/json'], 'body'=>'{"error":"multipart requires classic PHP"}'];
        }
        // Native SAPI has already applied PHP input limits and decoded the
        // GET and POST bags. Do not parse them a second time. Keep the
        // existing cookie grammar, non-POST form handling and response/
        // session/output guards unchanged. Restore superglobals before
        // application shutdown callbacks just as in the original adapter.
        if ($nativeSapi && $direct) $query = $_GET;
        else parse_str($input['query'], $query);
        $form = [];
        if ($type === 'application/x-www-form-urlencoded') {
            if ($nativeSapi && $direct && $input['method'] === 'POST') $form = $_POST;
            else parse_str($input['body'], $form);
        }
        $cookies = [];
        foreach (explode(';', $input['cookie']) as $part) {
            $pair = explode('=', trim($part), 2);
            if (count($pair) !== 2 || $pair[0] === '') continue;
            $name = str_replace(['.', ' '], '_', rawurldecode($pair[0]));
            if (str_contains($name, '[')) {
                return ['status'=>501, 'headers'=>['Content-Type: application/json'], 'body'=>'{"error":"array cookies require classic PHP"}'];
            }
            if (!array_key_exists($name, $cookies)) $cookies[$name] = rawurldecode($pair[1]);
        }
        $request = new Request($query, $form, [], $cookies, [], $server, $input['body']);
        $previous = [$_SERVER, $_GET, $_POST, $_COOKIE, $_FILES, $_REQUEST, $_ENV, $_SESSION ?? []];
        $level = ob_get_level();
        $_SERVER = $server;
        $_GET = $query;
        $_POST = $input['method'] === 'POST' ? $form : [];
        $_COOKIE = $cookies;
        $_FILES = $_SESSION = [];
        $_REQUEST = array_replace($_GET, $_POST);
        ob_start();
        self::phaseEnd('http_prepare', $phase);
        try {
            $phase = self::phaseStart();
            $response = $handle($request);
            self::phaseEnd('http_handle', $phase);
            $phase = self::phaseStart();
            if (!$response instanceof Response || $response instanceof StreamedResponse || $response instanceof BinaryFileResponse
                || $request->hasSession() || session_status() === PHP_SESSION_ACTIVE) {
                throw new \RuntimeException('Unsupported callback response or session; use classic PHP');
            }
            if (ob_get_level() !== $level + 1 || ob_get_length() !== 0 ||
                ($nativeSapi && headers_sent()) || headers_list() !== $baseline) {
                if ($nativeSapi) error_log('SAKER_NATIVE_ADAPTER_REJECTED phase=unexpected-sapi-output');
                throw new \RuntimeException('Unexpected SAPI output; callback requires a buffered framework response');
            }
            $response->prepare($request);
            $body = $response->getContent();
            if (!is_string($body)) throw new \RuntimeException('Unbuffered callback response');
            $headers = [];
            foreach ($response->headers->allPreserveCaseWithoutCookies() as $name => $values)
                foreach ($values as $value) $headers[] = $name.': '.$value;
            foreach ($response->headers->getCookies() as $cookie) $headers[] = 'Set-Cookie: '.$cookie;
            $result = ['status'=>$response->getStatusCode(), 'headers'=>$headers, 'body'=>$body];
            self::phaseEnd('http_response', $phase);
        } finally {
            $phase = self::phaseStart();
            while (ob_get_level() > $level) {
                if (!ob_end_clean()) throw new \RuntimeException('Non-removable output buffer');
            }
            if (session_status() === PHP_SESSION_ACTIVE) session_abort();
            [$_SERVER, $_GET, $_POST, $_COOKIE, $_FILES, $_REQUEST, $_ENV, $_SESSION] = $previous;
            if (!$nativeSapi || !headers_sent()) {
                header_remove();
                foreach ($baseline as $line) header($line, false);
            }
            self::phaseEnd('http_restore', $phase);
            if (self::$phaseProfile) {
                if (isset($result)) $result['headers'][] = 'X-Isekai-Phase: '.json_encode(self::$phases, JSON_THROW_ON_ERROR);
                self::$phases = [];
            }
        }
        return $result;
    }
}
