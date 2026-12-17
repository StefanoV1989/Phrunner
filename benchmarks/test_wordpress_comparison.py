from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import unittest

from wordpress_comparison import REQUIRED, Workload, compare, round_order, summaries


class MatrixTest(unittest.TestCase):
    def test_order_is_balanced(self):
        rounds=list(round_order(REQUIRED,4))
        self.assertEqual(rounds[0],rounds[1][::-1])
        self.assertEqual(rounds[2],rounds[3][::-1])
        self.assertNotEqual(rounds[0],rounds[2])

    @staticmethod
    def measure(**kwargs):
        resource={key:1 for key in ("cpu_pct_one_core","cpu_us_per_response",
                                   "ram_mib_median","ram_mib_sampled_peak")}
        return dict(rps=20,p50_ms=1,p95_ms=2,p99_ms=3,
                    resources={role:resource for role in ("runtime","database","total")})

    def run_matrix(self, output, wrong=False):
        @contextmanager
        def launch(mode):
            route=mode.split("-",1)[1]
            if wrong and mode=="tensekai-isekai":
                route="classic"
            yield SimpleNamespace(origin="http://127.0.0.1:5000",host="fixture.test",
                runtime_groups=["/fake-runtime"],db_group="/fake-db",
                manifest={"fixture":"unit-only"},prove=lambda _:("1"*64,route))
        return compare(launcher=launch,modes=REQUIRED,not_applicable={},
                       workloads=[Workload("home","/","fixture"),Workload("post","/?p=1","fixture"),
                                  Workload("search","/?s=fixture","fixture")],
                       output=output,load_cpus="0",repeats=2,concurrency=(1,),seconds=2,
                       measure=self.measure)

    def test_complete_matrix_and_classic_delta(self):
        with TemporaryDirectory() as output:
            result=self.run_matrix(output)
            self.assertEqual(len(result),12)
            self.assertTrue(all(x["runs"]==2 and x["rps_vs_tensekai_classic_pct"]==0 for x in result))

    def test_transport_errors_are_excluded_from_comparison_delta(self):
        base=dict(self.measure(),mode="tensekai-classic",load="home",concurrency=64,socket_errors=0)
        dirty=dict(base,mode="apache-fpm",socket_errors=16)
        rows=summaries([base,dirty])
        self.assertEqual(rows[1]["socket_errors_total"],16)
        self.assertFalse(rows[1]["clean_transport"])
        self.assertNotIn("rps_vs_tensekai_classic_pct",rows[1])

    def test_unqualified_optional_arm_does_not_erase_required_matrix(self):
        @contextmanager
        def launch(mode):
            if mode=="cairo-classic":
                raise RuntimeError("unqualified optional diagnostic")
            yield SimpleNamespace(origin="http://127.0.0.1:5000",host="fixture.test",
                runtime_groups=["/fake-runtime"],db_group="/fake-db",
                manifest={"fixture":"unit-only"},prove=lambda _:("1"*64,mode.split("-",1)[1]))
        with TemporaryDirectory() as output:
            result=compare(launcher=launch,modes=(*REQUIRED,"cairo-classic"),not_applicable={},
                workloads=[Workload("home","/","fixture"),Workload("post","/?p=1","fixture"),
                           Workload("search","/?s=fixture","fixture")],output=output,
                load_cpus="0",repeats=2,concurrency=(1,),seconds=2,
                measure=self.measure,optional_modes=("cairo-classic",))
            self.assertEqual(len(result),12)
            report=json.loads(Path(output,"wordpress-comparison.json").read_text())
            self.assertIn("cairo-classic",report["optional_failures"])
            self.assertIsNone(report["failure"])

    def test_wrong_mode_has_no_ranked_result(self):
        with TemporaryDirectory() as output:
            with self.assertRaisesRegex(ValueError,"wrong runtime mode"):
                self.run_matrix(output,wrong=True)
            report=json.loads(Path(output,"wordpress-comparison.json").read_text())
            self.assertIsNone(report["results"])
            self.assertIsNotNone(report["failure"])


if __name__=="__main__":
    unittest.main()
