from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from validation.p1410 import verify as v

HERE = Path(v.__file__).parent


class EvidenceArchive(unittest.TestCase):
    def test_reference(self):
        rows = v.evidence(HERE/"codex.zip")
        self.assertEqual(len(rows), 73)
        self.assertEqual(set(v.load(rows["answers.json"])), set(v.TASKS))

    def test_traversal(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)/"bad.zip"
            with ZipFile(p, "w") as z:
                z.writestr("../other.json", "{}")
            with self.assertRaises(ValueError):
                v.evidence(p)

    def test_pointer(self):
        files = {"a.json": b'{"a/b":[0]}'}
        for key, ok in (("a~1b/0", True), ("a~1b/-1", False), ("a~1b/1", False), ("a/b", False)):
            self.assertEqual(v.citation(dict(answer="Example", cite="a.json#/"+key), files), ok)

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            v.load(b'{"a":1,"a":2}')
