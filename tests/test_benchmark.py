import unittest

from tools.benchmark import run


class BenchmarkTests(unittest.TestCase):
    def test_fixed_corpus_and_pin_localization(self):
        report = run()
        cases = report["cases"]
        self.assertEqual(len(cases), len({r["case"] for r in cases}))
        self.assertEqual([r for r in cases if not r["ok"]], [])
        self.assertEqual(report["counts"], {
            "error": 105, "no_conflict": 17, "unknown": 5,
            "missed": 0, "false_alarms": 0, "failed": 0,
        })
        self.assertEqual(sum(bool(r["expected_bad_pins"]) for r in cases), 92)
