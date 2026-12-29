import unittest

from tools.six_board import sample, verify


class SixBoardTests(unittest.TestCase):
    def test_repair_keeps_missing_load_visible(self):
        result = verify(sample("boards"))
        self.assertEqual(result["cases"]["preview"], dict(status="incomplete", codes=["PT-MISSING-LOAD"]))

    def test_unrelated_board_drift_is_not_masked_by_uart_success(self):
        boards = sample("boards")
        components = boards["EEMind-Motor"]["netlist"]["components"]
        next(iter(next(iter(components.values()))["pinInfoMap"].values()))["net"] = "changed"
        with self.assertRaisesRegex(ValueError, "基线"):
            verify(boards)

    def test_missing_project_and_drc_are_rejected(self):
        boards = sample("boards")
        boards["EEMind-Motor"]["drc_count"] = None
        boards["EEMind-Motor"].pop("drc", None)
        with self.assertRaises(ValueError):
            verify(boards)
        del boards["EEMind-Motor"]
        with self.assertRaisesRegex(ValueError, "板卡"):
            verify(boards)
