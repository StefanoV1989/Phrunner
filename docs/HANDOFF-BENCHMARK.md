# Socket handoff benchmark — verified prototype

CI [47616622679](https://github.com/StefanoV1989/Phrunner/actions/runs/47616622679), exact commit 493939f63af4ef4e5723996eff8354be375d80d1, all 180 samples passed, Intel Xeon 6975P-C, four logical CPUs, PHP 8.5.13, 16 workers, classic PHP, native MySQL/libpq pools, one active site in benchmarks, plaintext loopback HTTP/1.1, no response cache. Separate two-site correctness test verified real SCM_RIGHTS descriptor transfer, fragmented initial headers, original peer metadata, POST body, persistent connection host veto and established connection continuing after independent dispatcher exit. All results matched within this runner; no causal comparison to older runners. Raw samples in socket-handoff-results artifact. C50 keepalive yields 98.44–100.10% direct throughput; C1 ping-close loses 31.92–33.40%, C50 ping-close loses 15.91–15.97%. No TLS/SNI/H2/QUIC, public bind, supervisor or cross-UID proof. Baseline proxy uses same worker and original edge; CPU/RSS in table include applicable process totals. Short samples, two passes, no universal performance guarantees.

| DB | C | Endpoint | Direct RPS | HTTP proxy RPS | Handoff RPS | Handoff vs direct % | Direct p95 ms | Proxy p95 ms | Handoff p95 ms | Proxy p99 ms | Handoff p99 ms | Proxy CPU cores | Handoff CPU cores | Proxy RSS MiB | Handoff RSS MiB |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| mysql | 1 | ping | 12230.56 | 8150.69 | 11939.85 | -2.38 | 0.116 | 0.172 | 0.118 | 0.192 | 0.132 | 0.98 | 0.98 | 68.0 | 67.6 |
| mysql | 1 | user | 3682.88 | 2740.73 | 3641.12 | -1.13 | 0.350 | 0.444 | 0.354 | 0.476 | 0.391 | 0.90 | 0.89 | 77.7 | 71.9 |
| mysql | 1 | search | 2531.00 | 2060.45 | 2528.07 | -0.12 | 0.502 | 0.583 | 0.501 | 0.619 | 0.539 | 0.75 | 0.71 | 78.4 | 72.3 |
| mysql | 1 | crud | 850.87 | 851.40 | 921.65 | 8.32 | 1.990 | 1.323 | 1.239 | 1.421 | 1.333 | 0.53 | 0.49 | 79.1 | 72.8 |
| mysql | 1 | ping-close | 7807.39 | 4911.82 | 5199.94 | -33.40 | 0.141 | 0.223 | 0.209 | 0.242 | 0.235 | 1.03 | 1.12 | 78.9 | 72.8 |
| mysql | 25 | ping | 53208.57 | 37144.08 | 53014.76 | -0.36 | 1.135 | 1.298 | 1.127 | 1.964 | 1.717 | 3.41 | 3.11 | 73.2 | 69.2 |
| mysql | 25 | user | 12809.54 | 10649.43 | 12698.77 | -0.86 | 3.226 | 3.844 | 3.248 | 5.210 | 4.626 | 2.39 | 2.22 | 77.6 | 71.9 |
| mysql | 25 | search | 8160.35 | 7333.59 | 8134.28 | -0.32 | 4.271 | 5.237 | 4.272 | 6.708 | 5.162 | 2.06 | 1.91 | 78.4 | 72.3 |
| mysql | 25 | crud | 3288.88 | 3011.64 | 3251.25 | -1.14 | 10.746 | 11.575 | 10.972 | 13.649 | 13.159 | 1.29 | 1.19 | 78.8 | 72.5 |
| mysql | 25 | ping-close | 34389.11 | 22980.13 | 28104.57 | -18.27 | 1.312 | 1.748 | 1.425 | 2.353 | 2.003 | 2.89 | 2.72 | 78.6 | 72.9 |
| mysql | 50 | ping | 51609.43 | 36096.00 | 51398.43 | -0.41 | 1.788 | 2.527 | 1.768 | 3.482 | 2.446 | 3.50 | 2.89 | 76.9 | 71.0 |
| mysql | 50 | user | 12855.01 | 10865.30 | 12759.90 | -0.74 | 4.696 | 6.276 | 4.710 | 7.673 | 5.338 | 2.42 | 2.20 | 78.0 | 72.2 |
| mysql | 50 | search | 8183.67 | 7396.79 | 8142.97 | -0.50 | 7.062 | 8.275 | 7.114 | 9.329 | 7.814 | 2.06 | 1.91 | 78.9 | 72.3 |
| mysql | 50 | crud | 3296.65 | 2772.18 | 3245.35 | -1.56 | 18.140 | 22.314 | 18.524 | 25.039 | 20.853 | 1.17 | 1.18 | 78.8 | 72.8 |
| mysql | 50 | ping-close | 36587.71 | 22609.39 | 30765.58 | -15.91 | 2.474 | 3.504 | 2.583 | 4.534 | 3.568 | 3.02 | 2.76 | 80.9 | 75.2 |
| postgres | 1 | ping | 13057.68 | 8465.97 | 12734.22 | -2.48 | 0.111 | 0.164 | 0.113 | 0.182 | 0.127 | 0.98 | 0.98 | 69.2 | 68.7 |
| postgres | 1 | user | 4062.27 | 3169.78 | 4148.03 | 2.11 | 0.353 | 0.425 | 0.341 | 0.479 | 0.404 | 0.67 | 0.64 | 78.8 | 72.2 |
| postgres | 1 | search | 2483.90 | 2089.88 | 2403.48 | -3.24 | 0.520 | 0.609 | 0.558 | 0.666 | 0.598 | 0.52 | 0.47 | 80.3 | 73.7 |
| postgres | 1 | crud | 1429.66 | 1259.12 | 1444.05 | 1.01 | 0.967 | 1.058 | 0.945 | 1.115 | 1.045 | 0.48 | 0.45 | 81.0 | 74.1 |
| postgres | 1 | ping-close | 8042.91 | 5201.94 | 5475.85 | -31.92 | 0.138 | 0.212 | 0.198 | 0.233 | 0.220 | 1.03 | 1.12 | 80.5 | 74.0 |
| postgres | 25 | ping | 53383.15 | 37468.21 | 55046.63 | 3.12 | 1.143 | 1.284 | 1.105 | 1.943 | 1.766 | 3.42 | 3.13 | 74.5 | 70.4 |
| postgres | 25 | user | 16812.98 | 13421.41 | 16639.82 | -1.03 | 2.965 | 3.264 | 3.002 | 4.662 | 4.566 | 2.38 | 2.15 | 79.1 | 72.7 |
| postgres | 25 | search | 8777.23 | 7688.32 | 8745.65 | -0.36 | 3.728 | 4.479 | 3.741 | 5.434 | 4.309 | 1.73 | 1.51 | 80.3 | 73.7 |
| postgres | 25 | crud | 6222.05 | 5390.09 | 6190.98 | -0.50 | 4.947 | 5.806 | 4.971 | 6.606 | 5.515 | 1.74 | 1.58 | 80.5 | 73.6 |
| postgres | 25 | ping-close | 34699.97 | 23369.68 | 28801.82 | -17.00 | 1.292 | 1.716 | 1.375 | 2.305 | 1.921 | 2.89 | 2.71 | 80.2 | 74.2 |
| postgres | 50 | ping | 53254.71 | 36822.01 | 53306.23 | 0.10 | 1.728 | 2.465 | 1.717 | 3.414 | 2.401 | 3.52 | 2.91 | 78.7 | 72.2 |
| postgres | 50 | user | 16840.46 | 13471.26 | 16679.89 | -0.95 | 4.017 | 5.729 | 3.989 | 7.596 | 5.273 | 2.42 | 2.13 | 80.0 | 73.4 |
| postgres | 50 | search | 8782.68 | 7746.85 | 8733.23 | -0.56 | 6.461 | 7.444 | 6.486 | 8.165 | 7.066 | 1.72 | 1.51 | 80.7 | 73.9 |
| postgres | 50 | crud | 6220.33 | 5487.52 | 6202.68 | -0.28 | 8.770 | 10.081 | 8.826 | 10.902 | 9.611 | 1.74 | 1.58 | 80.5 | 74.0 |
| postgres | 50 | ping-close | 37126.66 | 23237.79 | 31197.09 | -15.97 | 2.395 | 3.365 | 2.518 | 4.336 | 3.414 | 3.02 | 2.75 | 82.3 | 76.2 |
