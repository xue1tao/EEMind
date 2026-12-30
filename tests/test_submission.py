"""Keep the offline entry, public docs and recorded examples in sync, without network access."""
import json
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def millis(timestamp):
    hours, minutes, seconds, ms = map(int, re.split("[:,]", timestamp))
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + ms


class SubmissionTests(unittest.TestCase):
    def test_story_captions_and_chapters(self):
        story = json.loads((ROOT / "tools/demo/story.json").read_text(encoding="utf8"))
        srt = (ROOT / "docs/demo/EEMind.srt").read_text(encoding="utf8")
        blocks = srt.strip().split("\n\n")
        self.assertEqual(len(blocks), len(story))
        starts = {}
        last = -1
        for i, (scene, block) in enumerate(zip(story, blocks), 1):
            number, timing, text = block.splitlines()
            self.assertEqual((number, text), (str(i), scene[2]))
            start, end = map(millis, timing.split(" --> "))
            self.assertLess(last, start)
            self.assertLess(start, end)
            starts[scene[0]] = start
            last = end
        page = (ROOT / "评审入口.html").read_text(encoding="utf8")
        times = re.findall(r'<button data-t="([\d.]+)">', page)
        chapters = ("intro", "import", "review", "baseline", "locks", "switch", "cases",
                    "power", "missing", "judge")
        self.assertEqual([round(float(t) * 1000) for t in times], [starts[key] for key in chapters])

    def test_route_demo_chapters(self):
        srt = (ROOT / "docs/demo/route.srt").read_text()
        cues = [block.splitlines() for block in srt.strip().split("\n\n")]
        self.assertEqual(len(cues), 12)
        self.assertEqual(len((ROOT / "tools/demo/route-voice.txt").read_text().splitlines()), len(cues))
        starts = []
        previous = 0
        for i, (number, times, caption) in enumerate(cues, 1):
            start, end = map(millis, times.split(" --> "))
            self.assertEqual((int(number), start), (i, previous))
            self.assertTrue(caption and end > start)
            previous = end
            starts.append(start)
        page = (ROOT / "评审入口.html").read_text()
        times = re.findall(r'<button data-seek="([\d.]+)">', page)
        self.assertEqual([round(float(t)*1000) for t in times], [starts[i] for i in (0, 2, 3, 5, 7, 9, 10)])

    def test_local_links(self):
        for page in [ROOT / "README.md", ROOT / "ACCEPTANCE.md", *(ROOT / "docs").glob("*.md"),
                     ROOT / "tools/demo/README.md", ROOT / "评审入口.html"]:
            text = page.read_text(encoding="utf8")
            pattern = r'(?:href|src|poster)="([^"]+)"' if page.suffix == ".html" else r'\]\(([^)]+)\)'
            for link in re.findall(pattern, text):
                parsed = urlsplit(link)
                if not parsed.scheme and parsed.path:
                    with self.subTest(page=page.name, link=link):
                        target = (page.parent / unquote(parsed.path)).resolve()
                        self.assertTrue(target.is_relative_to(ROOT) and target.exists())
                        if target.is_file():
                            self.assertGreater(target.stat().st_size, 0)

    def test_demo_evidence(self):
        folder = ROOT / "docs/demo"
        with (folder / "EEMind.mp4").open("rb") as video:
            self.assertEqual(video.read(8)[4:], b"ftyp")
        self.assertTrue((folder / "cover.png").read_bytes().startswith(b"\x89PNG"))
        for name in ("upgrade", "boards", "rewired", "uart-levels", "power-partial"):
            with self.subTest(sample=name):
                path = ROOT / "examples/phase2" / (name + ".json")
                self.assertTrue(json.loads(path.read_text(encoding="utf8")))
