import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from eemind.protocol import capabilities, explain, verify


class AgentProtocol(unittest.TestCase):
    def test_closed(self):
        spec = capabilities()
        self.assertFalse(spec["output_schema"]["additionalProperties"])
        self.assertEqual(len(spec["input_schema"]["oneOf"]), 4)

    def test_evidence(self):
        self.assertEqual(explain({"status": "unknown"})["facts"], {"#/status": "unknown"})
        with self.assertRaises(ValueError):
            explain({"label": "fake"})

    def test_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.zip"
            p.write_bytes(b"abc")
            record = dict(filename=p.name, bytes=3, sha256=hashlib.sha256(b"abc").hexdigest())
            p.with_name("manifest.json").write_text(json.dumps(dict(commit="test", archives=[record])))
            self.assertEqual(verify(p)["commit"], "test")
            p.write_bytes(b"abd")
            with self.assertRaises(ValueError):
                verify(p)
