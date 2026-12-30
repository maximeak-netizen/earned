"""Every catalogued bypass must be sealed and every harmless reply must pass."""
import sys
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "src"), str(root / "tests")]

import corpus  # noqa: E402
import test_gate  # noqa: E402

suite = unittest.TestSuite()
for case in (test_gate.Attacks, test_gate.Benign):
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(case))
result = unittest.TextTestRunner(verbosity=1).run(suite)
print(f"{len(corpus.ATTACKS)} bypass cases, {len(corpus.BENIGN)} harmless cases")
if result.wasSuccessful() and len(corpus.ATTACKS) >= 40 and len(corpus.BENIGN) >= 20:
    print("redteam verification passed")
    sys.exit(0)
sys.exit(1)
