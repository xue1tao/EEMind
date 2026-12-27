import io
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from eemind.diagnostics import check
from eemind.__main__ import main
from eemind.bridge import project_roots
from eemind.paths import output_root
from eemind.workbench import Workbench


ROOT = Path(__file__).resolve().parents[1]


class PortableTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name) / "中文 目录"
        env = patch.dict(os.environ, EEMIND_PACKAGED="1", LOCALAPPDATA=str(self.dir),
                         EEMIND_OUTPUT_DIR="")
        env.start()
        self.addCleanup(env.stop)

    def test_paths(self):
        self.assertEqual(output_root(), self.dir / "EEMind/artifacts")
        self.assertEqual(Workbench(None).artifacts, output_root())
        os.environ["EEMIND_PACKAGED"] = ""
        self.assertEqual(output_root(), Path("artifacts"))
        os.environ["EEMIND_OUTPUT_DIR"] = str(self.dir)
        self.assertEqual(output_root(), self.dir.resolve())
        self.assertEqual(Workbench(None, ROOT).artifacts, ROOT)

    def test_check_without_editor(self):
        log = io.StringIO()
        with patch("eemind.diagnostics.find_cli", return_value=None), redirect_stdout(log):
            self.assertEqual(check(ROOT, self.dir / "missing.json"), 0)
        self.assertIn("离线模式", log.getvalue())
        self.assertEqual(list(output_root().iterdir()), [])

    def test_offline_without_profile(self):
        with patch.object(Path, "home", side_effect=AssertionError("unexpected profile lookup")), \
                patch("sys.argv", ["eemind", "replay"]), redirect_stdout(io.StringIO()) as log:
            main()
        self.assertIn("replay OK", log.getvalue())

    def test_missing_profile_and_explicit_config(self):
        with patch.object(Path, "home", side_effect=RuntimeError("no profile")), \
                patch("eemind.diagnostics.check", return_value=0) as probe:
            with patch("sys.argv", ["eemind", "check"]):
                self.assertEqual(main(), 0)
                self.assertIsNone(probe.call_args.args[1])
            with patch("sys.argv", ["eemind", "check", "--config", "explicit.json"]):
                self.assertEqual(main(), 0)
                self.assertEqual(probe.call_args.args[1], Path("explicit.json"))
        with self.assertRaisesRegex(ValueError, "--config"):
            project_roots(None)

    def test_missing_files_and_output_collision(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(check(self.dir, self.dir), 1)
            self.dir.touch()
            self.assertEqual(check(ROOT, self.dir), 1)
