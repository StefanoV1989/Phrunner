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

## Native frontend experiment

[CI 49809676884](https://github.com/StefanoV1989/Phrunner/actions/runs/49809676884), source be136297ec07d62bae1d023ed99ff75dfc99527a. Stock theme fixture homepage/search/empty search/post/404 status, Content-Type, Location and body exact against real PHP HTTP reference; unsupported method, REST, cookie, auth and nonce refused, not replayed. K1/K128 tracked-verified owners 1/4, disposable control and 16 timed C1/C64 measurements passed. Generic bounded SAPI capture, original template-loader, MySQL, no response cache. PHP-only negative control [49807465732](https://github.com/StefanoV1989/Phrunner/actions/runs/49807465732) proves request-sensitive init plugin is NOT equivalent with late neutral bootstrap. Shutdown, exit/bailout, destructors, arbitrary plugins and production Classic routing still unqualified. C64 3.853x paired against disposable diagnostic, not competitor or production Classic.

```json
{
  "1": {
    "rps": {
      "isekai": 394.50144149620417,
      "fresh": 92.74979852263785,
      "ratio": 4.2655468863526735
    },
    "cpu_us_per_response": {
      "isekai": 1611.5651777620858,
      "fresh": 9262.495354886658,
      "ratio": 0.17360394856544104
    },
    "p99_ms": {
      "isekai": 2.7815000000000003,
      "fresh": 11.446000000000002,
      "ratio": 0.24443518537369313
    }
  },
  "64": {
    "rps": {
      "isekai": 958.1849057214529,
      "fresh": 248.80434858801647,
      "ratio": 3.853363456855836
    },
    "cpu_us_per_response": {
      "isekai": 2031.4758725132513,
      "fresh": 12387.83688663337,
      "ratio": 0.16393127388470305
    },
    "p99_ms": {
      "isekai": 72.0255,
      "fresh": 268.2285,
      "ratio": 0.2696514973133606
    }
  }
}
```

## Overnight screening

[CI 49813170059](https://github.com/StefanoV1989/Phrunner/actions/runs/49813170059), all three jobs green. Epoch comparison: retain K128 as candidate; K64 paired C64 throughput +1.58%, CPU +0.35%, not sufficient to promote; K32 worse. Four real MySQL committed-data visibility gates (K1/K128, 1/4 owners) passed for externally edited post titles. This does not qualify arbitrary mutable options or plugin data. DB profiling 25,863 requests: mean open/cache setup 690.499 us, mean rollback/close 149.288 us, wall-clock elapsed, not CPU. Investigate generic DB pool safely rather than snapshot live connections. No new production defaults.

Early lifecycle [49813386775](https://github.com/StefanoV1989/Phrunner/actions/runs/49813386775) failed exact frontend comparison at fourth request: expected init URI /?p=4, rendered 4983. Preallocated symbol tables and guarded copy resolved earlier resize refusal, but correctness not established. Do not promote early mode or relax output assertion; diagnose global symbol collisions, opcache/JIT and request data lifecycle independently.

```json
{
  "32": {
    "1": {
      "rps": {
        "candidate": 535.6619473933167,
        "baseline": 541.192412441063,
        "ratio": 0.9901598689483813
      },
      "cpu_us_per_response": {
        "candidate": 1051.0661367611985,
        "baseline": 1036.2017821971813,
        "ratio": 1.0151728902733186
      },
      "p99_ms": {
        "candidate": 2.2835,
        "baseline": 2.0505,
        "ratio": 1.1055276858946232
      }
    },
    "64": {
      "rps": {
        "candidate": 1283.9891428452336,
        "baseline": 1290.6496440706742,
        "ratio": 0.9926698969030561
      },
      "cpu_us_per_response": {
        "candidate": 1311.9179066986624,
        "baseline": 1295.0363779193715,
        "ratio": 1.0076891907911694
      },
      "p99_ms": {
        "candidate": 53.927499999999995,
        "baseline": 53.639,
        "ratio": 1.0139265799698076
      }
    }
  },
  "64": {
    "1": {
      "rps": {
        "candidate": 539.993570933582,
        "baseline": 541.192412441063,
        "ratio": 0.9998379286654022
      },
      "cpu_us_per_response": {
        "candidate": 1039.9767420000544,
        "baseline": 1036.2017821971813,
        "ratio": 1.0026739401349238
      },
      "p99_ms": {
        "candidate": 2.089,
        "baseline": 2.0505,
        "ratio": 1.0185385835095138
      }
    },
    "64": {
      "rps": {
        "candidate": 1312.896416764196,
        "baseline": 1290.6496440706742,
        "ratio": 1.0158291677474613
      },
      "cpu_us_per_response": {
        "candidate": 1302.2526944919218,
        "baseline": 1295.0363779193715,
        "ratio": 1.003479677820002
      },
      "p99_ms": {
        "candidate": 53.0935,
        "baseline": 53.639,
        "ratio": 0.9898277425451036
      }
    }
  },
  "128": {
    "1": {
      "rps": {
        "candidate": 541.192412441063,
        "baseline": 541.192412441063,
        "ratio": 1
      },
      "cpu_us_per_response": {
        "candidate": 1036.2017821971813,
        "baseline": 1036.2017821971813,
        "ratio": 1
      },
      "p99_ms": {
        "candidate": 2.0505,
        "baseline": 2.0505,
        "ratio": 1
      }
    },
    "64": {
      "rps": {
        "candidate": 1290.6496440706742,
        "baseline": 1290.6496440706742,
        "ratio": 1
      },
      "cpu_us_per_response": {
        "candidate": 1295.0363779193715,
        "baseline": 1295.0363779193715,
        "ratio": 1
      },
      "p99_ms": {
        "candidate": 53.639,
        "baseline": 53.639,
        "ratio": 1
      }
    }
  }
}
```

## REST and early lifecycle follow-up

[REST 49816242355](https://github.com/StefanoV1989/Phrunner/actions/runs/49816242355) green: exact stock JSON/status/security headers for anonymous posts list/single, context=edit denied (401), invalid per_page (400), absent route (404), all five gates including fresh and K1/K128 1/4 owners. Unsupported authenticated/write routes refused; no general REST certification. [Wire pool 49816421270](https://github.com/StefanoV1989/Phrunner/actions/runs/49816421270) failed before fixture/benchmark because root Cargo.lock absent. Generate once, archive and build locked in corrected run; no pool speed or isolation conclusion. [Early 49815678423](https://github.com/StefanoV1989/Phrunner/actions/runs/49815678423) and [OPcache-off 49816591739](https://github.com/StefanoV1989/Phrunner/actions/runs/49816591739): fresh control exact response and 37 shutdown audit writes passed in tracing/no-JIT/no-OPcache arms, tracked failed with URI corruption, SIGSEGV, and zend_mm_heap corrupted respectively. Early snapshot remains disallowed. Separate full private-page COW discard versus tracked diagnostic with native crash stack trace, no core files retained/uploaded. No change to qualified experimental late frontend path.

## Wire pool decision and early allocator investigation

[49912111488](https://github.com/StefanoV1989/Phrunner/actions/runs/49912111488) green: null-schema mysqli authentication scoped to configured DB, negative credential/schema tests and eight direct/proxy correctness gates, eight paired arms. Four physical connections, 46,625 reuses, 46,629 acknowledged resets, zero discards. Wire proxy C64 paired RPS ratio .5304, CPU ratio 2.6211; **reject for this workload**, keep direct connection. Scoped default-schema variant not promoted to production. Native in-process mysqlnd remains a separate unqualified candidate.

[49912234874](https://github.com/StefanoV1989/Phrunner/actions/runs/49912234874) both early arms fail with matched 128 MiB limit. Real Zend heap usage restored to 2 MiB. COW stack: zend_mm_panic -> _emalloc -> zend_long_to_str -> zif_error_reporting. Tracked stack: zend_verify_ref_assignable_zval -> zend_assign_to_typed_ref. PHP 8.5.13 zend_copy_ini_directives uses persistent allocation for per-thread records, and error_reporting mutates entry pointers to request-allocated strings. Original probe restores only precision. New experimental scalar allowlist INI-record inventory/restoration candidate, rejects unsupported changes and does not replay arbitrary extension callbacks. Cause and fix not yet validated. Late frontend/REST green candidates unchanged.

```json
{
  "1": {
    "rps": {
      "proxy": 206.16267011204752,
      "direct": 369.89919971992833,
      "ratio": 0.5573511688116322
    },
    "cpu_us_per_response": {
      "proxy": 5220.716246607795,
      "direct": 1537.8139508049103,
      "ratio": 3.39545281717116
    },
    "p99_ms": {
      "proxy": 5.746,
      "direct": 3.248,
      "ratio": 1.8087550590257189
    }
  },
  "64": {
    "rps": {
      "proxy": 485.9306362219454,
      "direct": 916.5163355748214,
      "ratio": 0.5304295927243741
    },
    "cpu_us_per_response": {
      "proxy": 4731.9900662775435,
      "direct": 1805.3396294247777,
      "ratio": 2.621106304052212
    },
    "p99_ms": {
      "proxy": 140.87599999999998,
      "direct": 81.00200000000001,
      "ratio": 1.7648927551129323
    }
  }
}
```

## Early INI restoration correctness

[49915539699](https://github.com/StefanoV1989/Phrunner/actions/runs/49915539699) both green, OPcache disabled, matched 128 MiB PHP limit. Tracked-verified K1/K128 one/four owners plus disposable passed 2,533 exact frontend and shutdown SQL audit writes; COW one/four owners plus disposable passed 207. Eight gates total including independent disposable controls. Logs confirm error_reporting external INI record restoration and exact 2 MiB heap baseline. The previous reproducible crashes disappeared with the generic allowlisted INI inventory patch. No general proof of arbitrary INI callbacks, destructor/RSHUTDOWN, plugins, or production safety. Early timing not measured; full WP bootstrap per request is retained. Requalify OPcache on with tracing JIT and without JIT before performance screening. Wire proxy remains rejected for this workload.

## Early snapshot JIT qualification and performance decision (2026-12-17)

[49917688876](https://github.com/StefanoV1989/Phrunner/actions/runs/49917688876) both green with OPcache enabled, tracing JIT and JIT off. Each arm passed five gates and 2,533 exact shutdown audit rows, including disposable control. [49919108630](https://github.com/StefanoV1989/Phrunner/actions/runs/49919108630) green: same JIT-tracing binary, four balanced fresh/early pairs, fixed-count exact HTML and SQL shutdown audits, four owners, C1/C64, no error samples. Paired early/fresh RPS ratios 0.8713/0.9968, CPU ratios 1.0331/1.0452, p99 ratios 1.6858/1.2715. Early retains dynamic application bootstrap and is not a performance win in this workload. Do not promote as default accelerator; retain the generic INI correctness fix for independent common-engine regression, preserve the qualified restricted late-snapshot candidate, Classic for unqualified workloads. No cross-run direct comparison to the earlier late frontend benchmark (different lifecycle, audit workload and client). Full PHP lifecycle, plugin/admin qualification and native DBPool remain outstanding. 

```json
{
  "1": {
    "rps": {
      "early": 34.92667614964438,
      "fresh": 39.73980046250212,
      "ratio": 0.8713054012969432
    },
    "cpu_us_per_response": {
      "early": 17680.6640625,
      "fresh": 17114.2578125,
      "ratio": 1.0330934305447563
    },
    "p99_ms": {
      "early": 183.03759000000002,
      "fresh": 140.455507,
      "ratio": 1.685837243771565
    }
  },
  "64": {
    "rps": {
      "early": 131.77723501961844,
      "fresh": 136.1467357167812,
      "ratio": 0.9967651641336173
    },
    "cpu_us_per_response": {
      "early": 21147.4609375,
      "fresh": 20322.265625,
      "ratio": 1.045249900078644
    },
    "p99_ms": {
      "early": 990.210348,
      "fresh": 874.6889665,
      "ratio": 1.2714657496850088
    }
  }
}
```

## Native physical mysqlnd pool qualification (2026-12-17)

[49920697271](https://github.com/StefanoV1989/Phrunner/actions/runs/49920697271) green. The CI-only mysqli allocator compatibility variant distinguishes mysqlnd's persistent allocator (mysqli_init allocates this way even for normal connections) from cached persistent connections. Both arms disable mysqli.allow_persistent; native arm additionally requires zero active stream leases at snapshot seal and rollback, rejects wrong password and foreign schema in preflight, uses explicit scoped default-schema negotiation, and requires acknowledged physical resets and complete drain. Eight direct/native correctness gates plus eight timed arms, four balanced paired blocks at C1/C64. Across 8 native process runs, 64 physical sockets created (8 per run), 129680 reuses, 129744 acknowledged resets, 0 discards. All drained. C64 paired throughput +29.95%, p99 -22.77%, CPU/response +2.08%; C1 throughput +11.60%, CPU/response +7.00%, p99 -1.49%. Retain the native poll/physical/batch reset candidate for common-engine qualification, not the rejected external wire proxy. The higher throughput is not a CPU saving. Scoped schema and mysqli allocator compatibility are still experimental; general persistent-resource safety, arbitrary applications, early/late integration and negative/long-run regression remain unqualified. No claim of production readiness. Prior Symfony/Laravel sources and selected configurations unchanged.

```json
{
  "1": {
    "rps": {
      "native": 593.5415771952169,
      "direct": 532.7424748423784,
      "ratio": 1.1160215606485606
    },
    "cpu_us_per_response": {
      "native": 1134.2693462818702,
      "direct": 1059.9217920599658,
      "ratio": 1.06995225657638
    },
    "p99_ms": {
      "native": 2.0374999999999996,
      "direct": 2.0605,
      "ratio": 0.9850738884372139
    }
  },
  "64": {
    "rps": {
      "native": 1658.9991357137142,
      "direct": 1276.5099790722093,
      "ratio": 1.2994707083702064
    },
    "cpu_us_per_response": {
      "native": 1351.5164525264765,
      "direct": 1324.1577470660031,
      "ratio": 1.0207942870868338
    },
    "p99_ms": {
      "native": 42.29,
      "direct": 54.717,
      "ratio": 0.7723393177094289
    }
  }
}
```
