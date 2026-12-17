from pathlib import Path
from tempfile import TemporaryDirectory
from wordpress_metrics import docker_cgroup
import unittest

class ContainerScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.cg=root/"cgroup"
        self.proc=root/"proc"
        self.cid="a"*64
        self.group=self.cg/"system.slice"/f"docker-{self.cid}.scope"
        self.group.mkdir(parents=True)
        self.membership=self.proc/"72"/"cgroup"
        self.membership.parent.mkdir(parents=True)
        self.membership.write_text(f"0::/system.slice/docker-{self.cid}.scope\n")
        for filename,data in {"cgroup.procs":"72\n","cpu.stat":"usage_usec 19\n","memory.current":"4096\n"}.items():
            (self.group/filename).write_text(data)

    def resolve(self, inspect=None):
        if inspect is None:
            inspect=lambda *args,**kwargs:f"{self.cid} 72 true"
        return docker_cgroup("test-container",cgroot=self.cg,proc=self.proc,inspect=inspect)

    def test_dedicated_scope(self):
        self.assertEqual(self.resolve(),self.group)

    def test_host_or_wrong_container_not_measured(self):
        for path in ["/","/system.slice","/other/"+("b"*64),"/../"+self.cid]:
            with self.subTest(path=path):
                self.membership.write_text("0::"+path+"\n")
                with self.assertRaises(ValueError):
                    self.resolve()

    def test_other_pid_not_measured(self):
        (self.group/"cgroup.procs").write_text("73\n")
        with self.assertRaises(ValueError):
            self.resolve()

    def test_container_restart_rejected(self):
        records=iter([f"{self.cid} 72 true",f"{self.cid} 73 true"])
        with self.assertRaises(ValueError):
            self.resolve(lambda *args,**kwargs:next(records))

if __name__ == "__main__":
    unittest.main()
