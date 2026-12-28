from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from eemind.contracts import read_json
from eemind.ui import Server
from eemind.workbench import CASES, EXAMPLES, Workbench


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.work = Workbench(self.path / "config.json", self.path)

    def test_examples(self):
        for name, *_ in CASES:
            with self.subTest(case=name):
                data = self.work.review(dict(case=name, source="offline"))
                file = self.work.artifact(data["id"], "topology.json")
                self.assertEqual(read_json(file), data["graph"])
                self.assertIn("topology.html", data["files"])

    def test_engineering_drafts_cannot_bypass_release_or_reuse_results(self):
        source = self.work.template({"case": "p7-e2e-harness"})
        data = self.work.review(dict(**source, source="offline"))
        params = {"id":data["id"]}
        self.assertTrue(self.work.manufacture(params)["manufacturing"]["confirmed_ready"])
        routing = json.loads(source["system"])["harness"]["routing"]
        routing["boards"]["comm"]["x_mm"] = 720
        changed = dict(params, routing=routing)
        with self.assertRaisesRegex(ValueError, "短于空间路径"):
            self.work.manufacture(dict(changed, mode="confirmed"))
        self.assertTrue(self.work.testplan(changed)["testplan"]["stale"])
        self.assertFalse(self.work.manufacture(dict(params, mode="draft"))["manufacturing"]["confirmed_ready"])
        self.assertTrue(self.work.manufacture(params)["manufacturing"]["confirmed_ready"])

    def test_import_solve_and_blocked(self):
        data = self.work.review(dict(system=(EXAMPLES / "upgrade.json").read_text(encoding="utf8"),
                                     snapshots=(EXAMPLES / "boards.json").read_text(encoding="utf8"),
                                     source="offline"))
        for name, expected in (("uart-pins", "solved"), ("uart-blocked", "unsatisfiable")):
            result = self.work.solve(dict(id=data["id"], constraints=read_json(EXAMPLES / (name + ".json"))))
            self.assertEqual(result["solution"]["status"], expected)
            self.assertEqual("wiring.csv" in result["files"], expected == "solved")
            self.assertEqual("graph" in result, expected == "solved")
        self.assertEqual([r["status"] for r in data["graph"]["review"]].count("error"), 2)

    def test_untrusted_paths_and_duplicates(self):
        for case in ("../boards", "boards", "C:/Windows", None):
            with self.assertRaises(ValueError):
                self.work.review(dict(case=case, source="offline"))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.work.review(dict(system='{"boards":[],"boards":[]}', source="offline"))
        data = self.work.review(dict(case="uart", source="offline"))
        for file in ("../config.json", "01-invoke.json", "solved.json"):
            with self.assertRaises(ValueError):
                self.work.artifact(data["id"], file)

    @patch("eemind.workbench.capture")
    def test_live_only_on_explicit_project_match_and_once(self, capture):
        request = dict(case="upgrade", source="eda")
        with self.assertRaises(ValueError):
            self.work.review(dict(request, confirmed=["wrong"]))
        capture.assert_not_called()
        names = ["EEMind-Main-V2", "EEMind-Comm"]
        capture.return_value = read_json(EXAMPLES / "boards.json"), self.path
        data = self.work.review(dict(request, confirmed=names))
        self.work.solve(dict(id=data["id"], constraints=read_json(EXAMPLES / "uart-pins.json")))
        capture.assert_called_once_with(self.work.config, names, phase=5)

    def test_http_boundaries(self):
        server = Server(self.work)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def call(path, data=None, **headers):
            conn = HTTPConnection(*server.server_address, timeout=5)
            try:
                conn.request("GET" if data is None else "POST", path,
                             None if data is None else json.dumps(data),
                             {"Content-Type": "application/json", **headers})
                response = conn.getresponse()
                return response.status, response.read()
            finally:
                conn.close()

        payload = {"case": "upgrade", "source": "offline"}
        headers = {"X-EEMind": server.token}
        for path in ("/", "/app.js", "/diagram.js", "/style.css", "/compare.js", "/compare.css",
                     "/harness.js", "/harness.css", "/layout.js", "/layout.css", "/mating.js",
                     "/engineering.js", "/engineering.css", "/intelligence.js", "/intelligence.css"):
            status, raw = call(path)
            self.assertEqual(status, 200)
            if path == "/":
                self.assertIn(server.token.encode(), raw)
                self.assertNotIn(b"__TOKEN__", raw)
        self.assertEqual(len(json.loads(call("/api/cases")[1])), len(CASES))
        self.assertEqual(call("/api/cases", Host="other")[0], 403)
        self.assertEqual(call("/api/review", payload)[0], 403)
        self.assertEqual(call("/api/review", payload, Origin="https://other.invalid", **headers)[0], 403)
        self.assertEqual(call("/api/review", [], **headers)[0], 400)
        with server.busy:
            self.assertEqual(call("/api/review", payload, **headers)[0], 409)
        status, data = call("/api/review", payload, **headers)
        self.assertEqual(status, 200)
        base = "/files/" + json.loads(data)["id"] + "/"
        self.assertEqual(call(base + "topology.html")[0], 200)
        self.assertEqual(call(base + "../boards.json")[0], 404)
        self.assertEqual(call(base + "03-doctor.json")[0], 404)
        status, result = call("/api/compare", {"id": json.loads(data)["id"], "baseline": {"case": "uart"}}, **headers)
        self.assertEqual(status, 200)
        eco = json.loads(result)
        self.assertEqual(eco["eco"]["plan"]["status"], "solved")
        for name in ("eco.html", "eco.json", "changes.csv"):
            self.assertEqual(call("/files/" + eco["id"] + "/" + name)[0], 200)
        base_id = json.loads(data)["id"]
        status, prev = call("/api/harness", {"id": base_id, "action": "preview", "wires": []}, **headers)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(prev)["graph"]["wires"], [])
        status, asm = call("/api/assembly", {"id": base_id, "views": {"comm/J1": "rear"}}, **headers)
        self.assertEqual(status, 200)
        asm_data = json.loads(asm)
        self.assertEqual(asm_data["summary"]["status"], "error")
        for name in ("assembly.html", "harness.csv"):
            self.assertEqual(call("/files/" + asm_data["id"] + "/" + name)[0], 200)

    def test_comparison_uses_solved_snapshot_when_selected(self):
        base = self.work.review(dict(case="uart", source="offline"))
        target = self.work.review(dict(case="upgrade", source="offline"))
        cfg = read_json(EXAMPLES / "uart-pins.json")
        solved = self.work.solve(dict(id=target["id"], constraints=cfg))
        args = dict(id=solved["id"], baseline={"id":base["id"]})
        report = self.work.compare(args)
        self.assertEqual(report["eco"]["target"]["errors"], 0)
        self.assertEqual(report["eco"]["reuse"]["errors"], 2)
        self.assertEqual(report["eco"]["plan"]["status"], "unchanged")
        self.assertNotIn("wiring.csv", report["files"])
        for invalid in ({"source":"eda"}, {"id":"expired"}, {"case":"../uart"}):
            with self.assertRaises(ValueError):
                self.work.compare(dict(args, baseline=invalid))

    def test_repeated_solve_keeps_active_snapshot(self):
        base = self.work.review(dict(case="uart", source="offline"))
        self.work.pin({"id": base["id"]})
        data = self.work.review(dict(case="upgrade", source="offline"))
        cfg = read_json(EXAMPLES / "uart-pins.json")
        for _ in range(18):
            result = self.work.solve(dict(id=data["id"], constraints=cfg))
            self.assertEqual(result["solution"]["status"], "solved")
        self.assertEqual(len(self.work.sessions), 16)
        self.assertTrue(self.work.artifact(data["id"], "topology.json").exists())
        report = self.work.compare(dict(id=data["id"], baseline={"id": base["id"]}))
        self.assertEqual(report["eco"]["baseline"]["errors"], 0)
        self.assertEqual(len(self.work.sessions), 16)

    @patch("eemind.workbench.capture")
    def test_reject_mistyped_manifest_key_on_offline_import_and_eda(self, capture):
        typo = read_json(EXAMPLES / "i2c-addr-conflict.json")
        typo["i2c_device"] = typo.pop("i2c_devices")
        coexist = read_json(EXAMPLES / "i2c-addr-conflict.json")
        coexist["i2c_device"] = []
        snaps = (EXAMPLES / "boards.json").read_text(encoding="utf8")

        for name, spec in (("typo", typo), ("coexist", coexist)):
            with self.subTest(case=name), self.assertRaises(ValueError) as ctx:
                self.work.review(dict(system=json.dumps(spec), snapshots=snaps, source="offline"))
            msg = str(ctx.exception)
            self.assertIn("'i2c_device'", msg)
            self.assertIn("i2c_devices", msg)

        with self.assertRaises(ValueError) as ctx:
            self.work.review(dict(system=json.dumps(typo), source="eda",
                                  confirmed=["EEMind-Sensor", "EEMind-Sensor"]))
        self.assertIn("'i2c_device'", str(ctx.exception))
        capture.assert_not_called()
        self.assertEqual(self.work.sessions, {})
        self.assertEqual(list(self.path.iterdir()), [])

        server = Server(self.work)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection(*server.server_address, timeout=5)
        try:
            conn.request(
                "POST", "/api/review",
                json.dumps({"system": json.dumps(typo), "snapshots": snaps, "source": "offline"}),
                {"Content-Type": "application/json", "X-EEMind": server.token},
            )
            response = conn.getresponse()
            body = json.loads(response.read())
        finally:
            conn.close()
        self.assertEqual(response.status, 400)
        self.assertIn("'i2c_device'", body["error"])
        self.assertIn("i2c_devices", body["error"])
        self.assertEqual(list(self.path.iterdir()), [])

    def test_compare_rejects_non_object_constraints(self):
        target = self.work.review(dict(case="upgrade", source="offline"))
        before_dirs = set(Path(target["directory"]).iterdir())
        for bad in ("null", "[]", '"x"', "42", "true", [], 123, False):
            with self.subTest(constraints=bad), self.assertRaisesRegex(ValueError, "JSON 对象"):
                self.work.compare(dict(id=target["id"], baseline={"case": "uart"}, constraints=bad))
        self.assertEqual(set(Path(target["directory"]).iterdir()), before_dirs)
