<?php
// Disposable engine gate: one compiled file shared by path, never by request state.
final class IsekaiCompiledFixture {
    public static int $token = 0;
}
function isekai_compiled_check(bool $ok, string $message): void {
    if (!$ok) { throw new RuntimeException($message); }
}
function isekai_compiled_counter(): int {
    static $n = 0;
    return ++$n;
}
function isekai_compiled_begin(int $token): void {
    isekai_compiled_check(IsekaiCompiledFixture::$token === 0 && isekai_compiled_counter() === 1, 'compiled initial state');
    IsekaiCompiledFixture::$token = $token;
    isekai_compiled_check(session_status() === PHP_SESSION_NONE && session_id() === '', 'dirty session state');
    // Do not discard session warnings (the embed SAPI suppresses display_errors).
    isekai_compiled_check(!headers_sent(), 'session headers already sent before startup');
    set_error_handler(static function (int $level, string $message): bool {
        throw new RuntimeException('session setup warning: ' . $message);
    }, E_WARNING | E_NOTICE);
    try {
        $path = getenv('ISEKAI_SESSION_DIR');
        isekai_compiled_check(is_string($path) && is_dir($path) && is_writable($path), 'session directory');
        isekai_compiled_check(ini_set('session.use_cookies', '0') !== false && ini_get('session.use_cookies') === '0', 'session use_cookies configuration');
        isekai_compiled_check(ini_set('session.use_strict_mode', '0') !== false && ini_get('session.use_strict_mode') === '0', 'session strict_mode configuration');
        isekai_compiled_check(session_cache_limiter('') !== false && session_cache_limiter() === '', 'session cache limiter configuration');
        isekai_compiled_check(session_save_path($path) !== false && session_save_path() === $path, 'session save path configuration');
        isekai_compiled_check(session_id('isekai-' . $token) !== false && session_id() === 'isekai-' . $token, 'session ID configuration');
        isekai_compiled_check(session_start(), 'session start');
    } finally {
        restore_error_handler();
    }
    isekai_compiled_check($_SESSION === [], 'dirty session contents');
    $_SESSION['token'] = $token;
    if (getenv('ISEKAI_FULL_EXTENSIONS') === '1') {
        isekai_compiled_check(extension_loaded('curl') && extension_loaded('intl') && extension_loaded('pdo_sqlite'), 'required full extensions missing');
        $pdo = new PDO('sqlite::memory:');
        $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
        $pdo->exec('CREATE TABLE probe (token INTEGER NOT NULL)');
        $pdo->beginTransaction();
        $stmt = $pdo->prepare('INSERT INTO probe VALUES (?)');
        $stmt->execute([$token]);
        $GLOBALS['isekai_compiled_pdo'] = $pdo;
        $GLOBALS['isekai_compiled_stmt'] = $stmt;
        $curl = curl_init('http://127.0.0.1/');
        isekai_compiled_check($curl !== false && curl_setopt($curl, CURLOPT_PRIVATE, (string)$token), 'curl private state');
        $GLOBALS['isekai_compiled_curl'] = $curl;
        $fmt = new NumberFormatter('en_US', NumberFormatter::DECIMAL);
        $fmt->setAttribute(NumberFormatter::GROUPING_USED, 0);
        $GLOBALS['isekai_compiled_fmt'] = $fmt;
    }
}
function isekai_compiled_finish(int $token): void {
    isekai_compiled_check(IsekaiCompiledFixture::$token === $token && isekai_compiled_counter() === 2, 'compiled static isolation');
    isekai_compiled_check(session_status() === PHP_SESSION_ACTIVE && session_id() === 'isekai-' . $token && $_SESSION === ['token' => $token], 'session isolation');
    isekai_compiled_check(session_destroy(), 'session destroy');
    if (getenv('ISEKAI_FULL_EXTENSIONS') === '1') {
        $pdo = $GLOBALS['isekai_compiled_pdo'];
        isekai_compiled_check($pdo->inTransaction() && (int)$pdo->query('SELECT token FROM probe')->fetchColumn() === $token, 'PDO transaction isolation');
        isekai_compiled_check($pdo->rollBack() && (int)$pdo->query('SELECT COUNT(*) FROM probe')->fetchColumn() === 0, 'PDO rollback');
        isekai_compiled_check(curl_getinfo($GLOBALS['isekai_compiled_curl'], CURLINFO_PRIVATE) === (string)$token, 'curl handle isolation');
        isekai_compiled_check($GLOBALS['isekai_compiled_fmt']->format($token) === (string)$token, 'ICU formatter isolation');
        unset($GLOBALS['isekai_compiled_stmt'], $GLOBALS['isekai_compiled_pdo'], $GLOBALS['isekai_compiled_curl'], $GLOBALS['isekai_compiled_fmt']);
    }
}
