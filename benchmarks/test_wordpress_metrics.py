import unittest
from wordpress_metrics import MIB, parse_wrk, summarize


class BenchmarkMetricsTests(unittest.TestCase):
    def test_strict_latency_payload_and_transport_counts(self):
        row = parse_wrk("WP_METRIC 100 100 0 2000000 1000 2000 3000 0\n")
        self.assertEqual((row["rps"], row["p50_ms"], row["p95_ms"], row["p99_ms"]),
                         (50, 1, 2, 3))
        for bad in [
            "no output",
            "WP_METRIC 100 99 0 2000000 1000 2000 3000 0",
            "WP_METRIC 100 100 1 2000000 1000 2000 3000 0",
            "WP_METRIC 100 100 0 2000000 1000 2000 3000 1",
        ]:
            with self.assertRaises(ValueError):
                parse_wrk(bad)

    def test_socket_errors_are_reported_not_hidden(self):
        row=parse_wrk("WP_METRIC 2584 2584 0 10023129 246482 263435 270324 16\n",
                      report_socket_errors=True)
        self.assertEqual(row["socket_errors"],16)
        self.assertGreater(row["rps"],250)
        with self.assertRaises(ValueError):
            parse_wrk("WP_METRIC 100 100 1 2000000 1000 2000 3000 16\n",report_socket_errors=True)

    def test_joint_peak_and_per_request_cpu(self):
        def frame(t, rcpu, rmem, dcpu, dmem):
            return (t, {"runtime":(rcpu,rmem*MIB), "database":(dcpu,dmem*MIB),
                        "total":(rcpu+dcpu,(rmem+dmem)*MIB)})
        frames = [frame(0, 100, 200, 10, 200),
                  frame(1_000_000_000, 500_100, 400, 250_010, 200),
                  frame(2_000_000_000, 1_000_100, 200, 500_010, 500)]
        r = summarize(frames, 1000)
        self.assertEqual(r["runtime"]["cpu_pct_one_core"], 50)
        self.assertEqual(r["database"]["cpu_us_per_response"], 500)
        self.assertEqual(r["total"]["cpu_us_per_response"], 1500)
        self.assertEqual(r["total"]["ram_mib_sampled_peak"], 700)
        with self.assertRaises(ValueError):
            summarize(frames[:2], 1000)

if __name__ == "__main__":
    unittest.main()
