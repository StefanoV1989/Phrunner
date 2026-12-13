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
    public static function available(): bool
    {
        return function_exists('phrunner_run_once') && function_exists('phrunner_on_request')
            && (new \ReflectionFunction('phrunner_run_once'))->isInternal()
            && (new \ReflectionFunction('phrunner_on_request'))->isInternal();
    }

    public static function register(callable $factory, callable $handle, bool $warm): bool
    {
        if (!self::available()) return false;
        $resident = \phrunner_run_once(static fn() => $warm ? $factory() : null);
        \phrunner_on_request(static function (array $input) use ($factory, $handle, $resident, $warm): array {
            return self::dispatch($input, static fn(Request $request) => $handle($warm ? $resident : $factory(), $request));
        });
        return true;
    }

    public static function dispatch(array $input, callable $handle): array
    {
        $server = $input['server'];
        $server['REQUEST_METHOD'] = $input['method'];
        $server['REQUEST_URI'] = $input['uri'];
        $server['QUERY_STRING'] = $input['query'];
        $server['HTTP_COOKIE'] = $input['cookie'];
        $type = strtolower(trim(explode(';', $server['CONTENT_TYPE'] ?? '')[0]));
        if (str_starts_with($type, 'multipart/')) {
            return ['status'=>501, 'headers'=>['Content-Type: application/json'], 'body'=>'{"error":"multipart requires classic PHP"}'];
        }
        parse_str($input['query'], $query);
        $form = [];
        if ($type === 'application/x-www-form-urlencoded') parse_str($input['body'], $form);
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
        try {
            $response = $handle($request);
            if (!$response instanceof Response || $response instanceof StreamedResponse || $response instanceof BinaryFileResponse
                || $request->hasSession() || session_status() === PHP_SESSION_ACTIVE) {
                throw new \RuntimeException('Unsupported callback response or session; use classic PHP');
            }
            if (ob_get_level() !== $level + 1 || ob_get_length() !== 0 || headers_list() !== []) {
                throw new \RuntimeException('Unexpected SAPI output; callback requires a buffered framework response');
            }
            $response->prepare($request);
            $body = $response->getContent();
            if (!is_string($body)) throw new \RuntimeException('Unbuffered callback response');
            $headers = [];
            foreach ($response->headers->allPreserveCaseWithoutCookies() as $name => $values)
                foreach ($values as $value) $headers[] = $name.': '.$value;
            foreach ($response->headers->getCookies() as $cookie) $headers[] = 'Set-Cookie: '.$cookie;
            return ['status'=>$response->getStatusCode(), 'headers'=>$headers, 'body'=>$body];
        } finally {
            while (ob_get_level() > $level) {
                if (!ob_end_clean()) throw new \RuntimeException('Non-removable output buffer');
            }
            if (session_status() === PHP_SESSION_ACTIVE) session_abort();
            [$_SERVER, $_GET, $_POST, $_COOKIE, $_FILES, $_REQUEST, $_ENV, $_SESSION] = $previous;
            header_remove();
        }
    }
}
