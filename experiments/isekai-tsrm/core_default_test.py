"""Exercise the consolidated runtime without a hand-assembled profile."""
import os
def default_environment(env):
    if os.environ.get("TENSEKAI_TEST_CORE_DEFAULT") != "1":
        return False
    for key in ("TENSEKAI_CORE_PROFILE", "TENSEKAI_HTTP_K128",
                "SAKER_EXPERIMENTAL_FIXED32", "SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR",
                "SAKER_EXPERIMENTAL_FIXED32_MYSQL_POOL", "SAKER_EXPERIMENTAL_FIXED32_PG_POOL",
                "PHRUNNER_NATIVE_PHYSICAL", "PHRUNNER_NATIVE_BATCH_RESET",
                "PHRUNNER_NATIVE_MYSQL_SYNC_RESET", "PHRUNNER_NATIVE_MYSQL_POLL_READ",
                "PHRUNNER_NATIVE_MYSQL_FIBER_WAIT", "USE_ZEND_ALLOC"):
        env.pop(key, None)
    return True

def assert_default(log):
    assert "TENSEKAI_CORE_DEFAULT_ACTIVE source=native-adapter" in log, log[-6000:]
    assert "k128=on" in log, log[-6000:]
