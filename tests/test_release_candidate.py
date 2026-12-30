import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools import release_candidate as rc


class CandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_pinned_board_requires_original_bytes_and_license(self):
        board, = (rc.ROOT / "examples/p97").glob("*.ioc")
        raw = board.read_bytes()
        for content, license_text, expected in [(raw, b"license", None),
                                                (raw.replace(b"\n", b"\r\n"), b"license", "checksum"),
                                                (raw, b"", "license")]:
            with ZipFile(self.root / "board.zip", "w") as archive:
                archive.writestr("examples/p97/test.ioc", content)
                archive.writestr("eemind/data/STM32-LICENSE.txt", license_text)
                if expected:
                    with self.assertRaisesRegex(ValueError, expected):
                        rc.contest_bundle.check_board(archive)
                else:
                    rc.contest_bundle.check_board(archive)

    def test_report_parity_rejects_missing_extra_and_changed_files(self):
        left, right = self.root / "source", self.root / "portable"
        for directory in (left, right):
            directory.mkdir()
        with self.assertRaisesRegex(ValueError, "empty inventory"):
            rc.compare_cube_reports(left, right)
        (left / "copy.ioc").write_bytes(b"PA9")
        for a, b in [(left, right), (right, left)]:
            with self.assertRaisesRegex(ValueError, "copy.ioc"):
                rc.compare_cube_reports(a, b)
        (right / "copy.ioc").write_bytes(b"PB6")
        with self.assertRaisesRegex(ValueError, "copy.ioc"):
            rc.compare_cube_reports(left, right)
        (right / "copy.ioc").write_bytes(b"PA9")
        self.assertEqual(rc.compare_cube_reports(left, right), 1)

    def test_contest_topic(self):
        for name in ("README.md", "docs/contest.md"):
            self.assertIn("#嘉立创EDA AI生态热身赛", (rc.ROOT / name).read_text(encoding="utf8").splitlines())

    def test_checksum_binds_name_and_bytes(self):
        package = self.root / "app.zip"
        package.write_bytes(b"abc")
        sidecar = self.root / "app.zip.sha256"
        digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        sidecar.write_text(f"{digest}  other.zip", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "filename"):
            rc.fingerprint(package)
        sidecar.write_text(f"{digest}  app.zip", encoding="ascii")
        self.assertEqual(rc.fingerprint(package)["bytes"], 3)
        package.write_bytes(b"xyz")
        with self.assertRaisesRegex(ValueError, "Checksum"):
            rc.fingerprint(package)

    def test_revision_mismatch_stops_before_launch(self):
        package = self.root / "contest.zip"
        with ZipFile(package, "w") as archive:
            archive.writestr("EEMind/REVISION.txt", "incorrect")
        with patch.object(rc.subprocess, "run") as launch:
            with self.assertRaisesRegex(ValueError, "revision"):
                rc.verify_launcher(package, "a" * 40, self.root)
            launch.assert_not_called()

    def test_reject_dirty_checkout_and_existing_output(self):
        with patch.object(rc.subprocess, "check_output", return_value=b" M README.md"):
            with self.assertRaisesRegex(ValueError, "pending"):
                rc.candidate(self.root / "new")
        with patch.object(rc, "clean_revision", return_value="a" * 40):
            with self.assertRaises(FileExistsError):
                rc.candidate(self.root)

    def test_build_failure_leaves_no_candidate(self):
        with patch.object(rc, "clean_revision", return_value="a" * 40), \
             patch.object(rc.build_windows, "build", side_effect=RuntimeError("build failed")):
            with self.assertRaisesRegex(RuntimeError, "build failed"):
                rc.candidate(self.root / "out")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_missing_or_incorrect_judge_output(self):
        from tools.robot_check import export
        export(self.root / "robot")
        revision = rc.judge.read(self.root / "robot/report.json")["revision"]
        import sys
        cube = rc.judge.cube_replay([sys.executable, "-X", "utf8", "-m", "eemind"],
                                    rc.ROOT / "examples/phase2", self.root)
        units = rc.judge.units_replay([sys.executable, "-X", "utf8", "-m", "eemind"],
                                     rc.ROOT / "examples/phase2", self.root)
        extra = dict(cubemx=cube, units=units, robot_revision=revision, passed=True, production=dict(code=2, files=0),
                     six_board=dict(cases=dict(preview=dict(codes=["PT-MISSING-LOAD"]))))
        (self.root / "extended.json").write_text(json.dumps(extra), encoding="utf8")
        (self.root / "production.log").write_text("PT-OVERLOAD", encoding="utf8")
        summary = self.root / "summary.json"
        summary.write_text("[]", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "case list"):
            rc.check_reports(self.root)
        (self.root / "index.html").write_text("index", encoding="utf8")
        records = []
        for key, _, _, code in rc.judge.CASES:
            run = self.root / key / "run"
            run.mkdir(parents=True)
            files = sorted(rc.judge.EXPORTS.get(key, rc.judge.TOPOLOGY))
            for name in files:
                (run / name).write_text("<html>" if name.endswith(".html") else "{}", encoding="utf8")
            records.append(dict(case=key, passed=True, exit_code=code, files=files))
        summary.write_text(json.dumps(records), encoding="utf8")
        self.assertEqual(rc.check_reports(self.root), {"cases": 7, "exports": 31})
        data = self.root / "units/report/datasheet_extract.json"
        raw = data.read_bytes()
        changed = json.loads(raw)
        changed["candidates"][1]["normalized_value"] = 0
        data.write_text(json.dumps(changed), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "资料换算"):
            rc.check_reports(self.root)
        data.write_bytes(raw)
        stale = self.root / "units/stale/datasheet_extract.json"
        original = stale.read_bytes()
        changed = json.loads(original)
        changed["candidates"][0]["decision"] = "accepted"
        stale.write_text(json.dumps(changed), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "过期决定"):
            rc.check_reports(self.root)
        stale.write_bytes(original)
        contrast = self.root / "cubemx/repair/crossed/report/cubemx.json"
        original = contrast.read_bytes()
        altered = json.loads(original)
        altered["pins"][0]["reached"] = altered["pins"][0]["targets"]
        contrast.write_text(json.dumps(altered), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "实际端点"):
            rc.check_reports(self.root)
        contrast.write_bytes(original)
        (self.root / "strict-production").mkdir()
        leak = self.root / "strict-production/bom.csv"
        leak.write_text("unexpected", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "Extended"):
            rc.check_reports(self.root)
        leak.unlink()
        records[0]["exit_code"] = 0
        summary.write_text(json.dumps(records), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "Failed judge case"):
            rc.check_reports(self.root)
        records[0]["exit_code"] = 2
        summary.write_text(json.dumps(records), encoding="utf8")
        (self.root / "solve/run/wiring.csv").unlink()
        with self.assertRaisesRegex(ValueError, "wiring.csv"):
            rc.check_reports(self.root)
