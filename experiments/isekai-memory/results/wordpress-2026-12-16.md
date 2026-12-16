# WordPress 7.2 / MySQL ISEKAI Mode diagnostic — 2026-12-16

[CI 49803055788](https://github.com/StefanoV1989/Phrunner/actions/runs/49803055788), source 94dc84c7dbfc138ae738370179ea322a0896252e. Both jobs green. Stock WordPress and PHP-only resident authentication preflights passed for admin/subscriber/anonymous. Tracked-verified K1/K128 with one/four owners, fresh control and twelve timed sessions passed. Real WP_Query, signed cookies, capability checks, static/global/filter/object-cache canaries, MySQL session variable and unfinished transaction rollback/close. No live mysqli handle at seal. Generic experimental arena 256 MiB, observed boot allocation high water 69,206,016 bytes (~66 MiB), not total RSS. PHP/Rust PGO and ThinLTO; 6 paired blocks, C1/C64, same gateway and DB, tracing JIT. No response cache. Fresh control is the disposable laboratory bootstrap plus equivalent query handler, **not** production Classic or a competing web server.

C64 paired 5.645x throughput, CPU ratio .09686, p99 ratio .19017. No claim of complete WordPress frontend, plugin/theme, admin, REST or production compatibility. Full boot may freeze request-sensitive hooks, options and external state; must check semantic equivalence, not merely memory restoration. No framework references in the server core.

```json
{
  "1": {
    "rps": {
      "isekai": 378.11283632592654,
      "fresh": 67.68654408090578,
      "ratio": 5.5260160498193605
    },
    "cpu_us_per_response": {
      "isekai": 1475.0230328448192,
      "fresh": 12246.902654867255,
      "ratio": 0.12157294859441632
    },
    "p99_ms": {
      "isekai": 3.521,
      "fresh": 17.740499999999997,
      "ratio": 0.19661928900098505
    }
  },
  "64": {
    "rps": {
      "isekai": 1005.909578599043,
      "fresh": 177.91077874949445,
      "ratio": 5.645069611211849
    },
    "cpu_us_per_response": {
      "isekai": 1682.81974593029,
      "fresh": 17404.03775395937,
      "ratio": 0.09685584579388942
    },
    "p99_ms": {
      "isekai": 72.4785,
      "fresh": 377.952,
      "ratio": 0.19016571132940815
    }
  }
}
```
