<?php
declare(strict_types=1);

namespace Tensekai\Tooling;

/**
 * Structural discovery only: reading a supported shape neither executes
 * bootstrap nor qualifies its effects for a neutral snapshot.
 */
final class EntrypointInspector
{
    public const MAX_BYTES = 131072;

    private int $at = 0;
    private mixed $neutralState = null;
    private int $literalNodes = 0;
    private function __construct(private readonly array $tokens) {}

    /** @return 'classic'|'combined-candidate'|'split-candidate' */
    public static function inspect(string $source): string
    {
        return self::fromSource($source)?->entrypoint(false) ?? 'classic';
    }

    /**
     * Compile a narrow, side-effect-free bootstrap value as data. This is
     * not a PHP execution plan or authorization to run the request handler.
     *
     * @return null|array{schema:int,shape:string,state:mixed}
     */
    public static function neutralPlan(string $source): ?array
    {
        $parser = self::fromSource($source);
        if ($parser === null || ($shape = $parser->entrypoint(true)) === 'classic') {
            return null;
        }
        return ['schema'=>1, 'shape'=>$shape, 'state'=>$parser->neutralState];
    }

    private static function fromSource(string $source): ?self
    {
        if (strlen($source) > self::MAX_BYTES || !function_exists('token_get_all')) {
            return null;
        }
        try {
            $tokens = token_get_all($source, TOKEN_PARSE);
        } catch (\ParseError) {
            return null;
        }
        $tokens = array_values(array_filter($tokens, static fn ($t) =>
            !is_array($t) || !in_array($t[0], [T_WHITESPACE,T_COMMENT,T_DOC_COMMENT], true)));
        return new self($tokens);
    }

    private function take(int|string $expected, ?string $text = null): bool
    {
        $token = $this->tokens[$this->at] ?? null;
        $matches = is_int($expected)
            ? is_array($token) && $token[0] === $expected && ($text === null || $token[1] === $text)
            : $token === $expected;
        $this->at += (int) $matches;
        return $matches;
    }

    private function runtimeCall(string $method): bool
    {
        return $this->take(T_NAME_FULLY_QUALIFIED, '\Tensekai\Runtime')
            && $this->take(T_DOUBLE_COLON) && $this->take(T_STRING, $method)
            && $this->take('(');
    }

    /** TOKEN_PARSE checked syntax; only punctuation tokens can close this body. */
    private function balanced(string $open, string $close): bool
    {
        if (!$this->take($open)) {
            return false;
        }
        $depth = 1;
        while ($this->at < count($this->tokens)) {
            $token = $this->tokens[$this->at++];
            if ($token === $open || ($open === '{' && is_array($token)
                && in_array($token[0], [T_CURLY_OPEN, T_DOLLAR_OPEN_CURLY_BRACES], true))) {
                ++$depth;
            } elseif ($token === $close && --$depth === 0) {
                return true;
            }
        }
        return false;
    }

    private function closure(?string $capture = null): bool
    {
        if (!$this->take(T_STATIC) || !$this->take(T_FUNCTION) || !$this->balanced('(', ')')) {
            return false;
        }
        if ($capture !== null && !($this->take(T_USE) && $this->take('(')
            && $this->take(T_VARIABLE, $capture) && $this->take(')'))) {
            return false;
        }
        // Keep the first accepted contract deliberately narrow. Unknown
        // types, wrappers, imports and includes are not guessed.
        if ($this->take(':') && !($this->take(T_ARRAY) || $this->take(T_STRING, 'object'))) {
            return false;
        }
        return $this->balanced('{', '}');
    }

    private function bootstrap(bool $neutral): bool
    {
        if (!$neutral) {
            return $this->closure();
        }
        if (!($this->take(T_STATIC) && $this->take(T_FUNCTION)
            && $this->take('(') && $this->take(')'))) {
            return false;
        }
        $typed = $this->take(':');
        if (($typed && !$this->take(T_ARRAY)) || !$this->take('{') || !$this->take(T_RETURN)) {
            return false;
        }
        [$ok, $value] = $this->literal(0);
        if (!$ok || ($typed && !is_array($value)) || !$this->take(';') || !$this->take('}')) {
            return false;
        }
        $this->neutralState = $value;
        return true;
    }

    /** Only explicitly supported PHP literals with exact interchange semantics. */
    private function literal(int $depth): array
    {
        if ($depth > 6 || ++$this->literalNodes > 128) {
            return [false, null];
        }
        if ($this->take('[')) {
            $items = [];
            if ($this->take(']')) {
                return [true, $items];
            }
            do {
                [$ok, $item] = $this->literal($depth + 1);
                if (!$ok) {
                    return [false, null];
                }
                $items[] = $item;
                if ($this->take(']')) {
                    return [true, $items];
                }
                if (!$this->take(',')) {
                    return [false, null];
                }
            } while (!$this->take(']'));
            return [true, $items];
        }
        $token = $this->tokens[$this->at] ?? null;
        if (!is_array($token)) {
            return [false, null];
        }
        [$kind, $raw] = $token;
        if ($kind === T_STRING && in_array($raw, ['null','true','false'], true)) {
            ++$this->at;
            return [true, match ($raw) {'null'=>null, 'true'=>true, 'false'=>false}];
        }
        if ($kind === T_LNUMBER && strlen($raw) <= 9
            && strspn($raw, '0123456789') === strlen($raw)
            && ($raw === '0' || $raw[0] !== '0')) {
            ++$this->at;
            return [true, (int) $raw];
        }
        // Avoid quoting, escape, interpolation and encoding ambiguities.
        if ($kind === T_CONSTANT_ENCAPSED_STRING && strlen($raw) <= 258
            && str_starts_with($raw,"'") && str_ends_with($raw,"'")) {
            $value = substr($raw, 1, -1);
            for ($i = 0, $len = strlen($value); $i < $len; ++$i) {
                $byte = ord($value[$i]);
                if ($byte < 32 || $byte > 126 || $byte === 39 || $byte === 92) {
                    return [false, null];
                }
            }
            ++$this->at;
            return [true, $value];
        }
        return [false, null];
    }

    private function entrypoint(bool $neutral): string
    {
        if (!$this->take(T_OPEN_TAG)) {
            return 'classic';
        }
        if ($this->take(T_DECLARE) && !($this->take('(') && $this->take(T_STRING, 'strict_types')
            && $this->take('=') && $this->take(T_LNUMBER, '1') && $this->take(')') && $this->take(';'))) {
            return 'classic';
        }

        $token = $this->tokens[$this->at] ?? null;
        if (is_array($token) && $token[0] === T_VARIABLE) {
            $capture = $token[1];
            ++$this->at;
            return $this->take('=') && $this->runtimeCall('runOnce') && $this->bootstrap($neutral)
                && $this->take(')') && $this->take(';') && $this->runtimeCall('request')
                && $this->closure($capture) && $this->take(')') && $this->take(';')
                && $this->at === count($this->tokens) ? 'split-candidate' : 'classic';
        }

        return $this->runtimeCall('run') && $this->bootstrap($neutral) && $this->take(',')
            && $this->closure() && $this->take(')') && $this->take(';')
            && $this->at === count($this->tokens) ? 'combined-candidate' : 'classic';
    }
}
