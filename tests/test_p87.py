"""Independent regressions for the P8 handoff findings."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from eemind.contracts import read_json
from eemind.repair import RepairError
from eemind.workbench import Workbench

ROOT = Path(__file__).resolve().parents[1]
P8 = ROOT / "examples/p8"


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.work = Workbench(self.folder / "config.json", self.folder)
        self.spec = read_json(P8 / "p8-e2e-workbench.json")
        self.boards = read_json(P8 / "p8-boards.json")
        self.session = self.work.review(dict(system=json.dumps(self.spec),
                                            snapshots=json.dumps(self.boards), source="offline"))["id"]

    def test_malformed_consent_never_reaches_model_or_changes_files(self):
        prev = self.work.repair(dict(id=self.session, action="preview"))["preview"]
        self.assertTrue(prev["can_apply"])
        before = set(self.folder.rglob("*"))
        with patch("eemind.assistant._resolve_api_key") as resolve:
            for bad in ("false", "true", 0, 1, [], {}, None):
                for field in ("enabled", "allow_external_upload"):
                    request = dict(id=self.session, adapter="openai_compatible", enabled=True,
                                   allow_external_upload=True)
                    request[field] = bad
                    with self.assertRaisesRegex(ValueError, field):
                        self.work.assistant(request)
                with self.assertRaisesRegex(ValueError, "overwrite_existing"):
                    self.work.datasheet(dict(id=self.session, action="apply", overwrite_existing=bad))
                with self.assertRaises(RepairError) as err:
                    self.work.repair(dict(id=self.session, action="apply",
                                          preview_id=prev["preview_id"], confirmed=bad))
                self.assertEqual(err.exception.code, "cancelled")
            resolve.assert_not_called()
        self.assertEqual(set(self.folder.rglob("*")), before)
        self.assertFalse(self.work.applied_previews)
