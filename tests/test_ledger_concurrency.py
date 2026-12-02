import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import notostack
from notostack.ledger import load_ledger

PROCESSES = 4
RECORDS_PER_PROCESS = 40
SOURCE_ROOT = str(Path(notostack.__file__).resolve().parent.parent)
WORKER = (
    "import sys\n"
    "from pathlib import Path\n"
    "from notostack.catalog import Model\n"
    "from notostack.ledger import record\n"
    "catalog = (Model('m', 'free', 'p', None, None),)\n"
    "path = Path(sys.argv[1])\n"
    "for i in range(int(sys.argv[2])):\n"
    "    record(path, catalog, 'm', 1, 3, 1.0)\n"
)


class ConcurrentRecordTests(unittest.TestCase):
    def test_parallel_processes_lose_no_updates(self):
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([SOURCE_ROOT, os.environ.get("PYTHONPATH", "")])}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ledger.json")
            workers = [
                subprocess.Popen(
                    [sys.executable, "-c", WORKER, str(path), str(RECORDS_PER_PROCESS)],
                    env=env,
                    stderr=subprocess.PIPE,
                )
                for _ in range(PROCESSES)
            ]
            errors = [worker.communicate()[1].decode() for worker in workers]
            self.assertEqual([w.returncode for w in workers], [0] * PROCESSES, errors)
            usage = load_ledger(path).models["m"]
            self.assertEqual(usage.requests, PROCESSES * RECORDS_PER_PROCESS)
            self.assertEqual(usage.tokens, PROCESSES * RECORDS_PER_PROCESS * 3)
            leftovers = [p.name for p in Path(directory).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
