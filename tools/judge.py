"""Exercise the public offline CLI. Works with the isolated Windows runtime, stdlib only."""
import argparse
from collections import Counter
import csv
from datetime import datetime
from hashlib import sha256
from html import escape
import re
import json
import os
from pathlib import Path
from string import Template
import subprocess
import sys
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ("upgrade", "串口收发冲突", "UART-01、UART-02", 2),
    ("power-budget", "共轨电流预算", "550 mA 负载，超出 50 mA", 2),
    ("i2c-addr-conflict", "I²C 地址冲突", "两台设备共用 0x48", 2),
    ("i2c-addr-incomplete", "I²C 地址缺失", "资料不足，保留待确认", 3),
    ("solve", "锁定电源与地线", "交换第 2、3 针，复验 4 组", 0),
    ("blocked", "额外锁定第 2 针", "约束无解，无接线表或新清单", 2),
    ("compare", "主控改版对比", "新增 8 针，变更 4 针，影响 2 根线", 2),
]
RULES = {"upgrade": ["UART-01", "UART-02"], "power-budget": ["PWR-08"],
         "i2c-addr-conflict": ["I2C-03"], "i2c-addr-incomplete": ["I2C-06"]}
TOPOLOGY = {"topology.json", "topology.html"}
DIAGNOSTICS = {"before.json", "before.html", "solution.json", "solution.html"}
SOLVED = DIAGNOSTICS | TOPOLOGY | {"wiring.csv", "solved.json"}
EXPORTS = {"solve": SOLVED, "blocked": DIAGNOSTICS,
           "compare": SOLVED | {"changes.csv", "eco.html", "eco.json"}}


def require(condition, label):
    if not condition:
        raise ValueError(label)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def verify_bundle(root, exe):
    """Detect missing, edited or mixed files before running the offline examples."""
    require(exe == (root / "EEMind-Windows-x64/EEMind.exe").resolve(), "请选择评审包内的便携版")
    manifest = read(root / "BUNDLE.json")
    require(isinstance(manifest, dict), "评审包清单格式错误")
    revision = manifest.get("commit")
    require(isinstance(revision, str) and re.fullmatch("[0-9a-f]{40}", revision), "提交号错误")
    hashes = manifest.get("files")
    needed = {"REVISION.txt", "tools/judge.py", "EEMind-Windows-x64/EEMind.exe",
              "README.md", "评审入口.html", "docs/demo/EEMind.mp4", "docs/demo/route.mp4", "docs/demo/route.srt", "docs/demo/pins.mp4"}
    require(isinstance(hashes, dict) and needed <= hashes.keys(), "评审包文件清单不完整")
    for name, expected in hashes.items():
        require(not any(part in ("", ".", "..") for part in name.split("/"))
                and ":" not in name and "\\" not in name, "评审包文件路径错误")
        path = root / name
        require(path.resolve().is_relative_to(root.resolve()) and path.is_file() and not path.is_symlink(),
                f"文件缺失或位置异常：{name}")
        if sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"文件内容与版本不符：{name}")
    require((root / "REVISION.txt").read_text(encoding="ascii").strip()
            == f"https://github.com/xue1tao/EEMind/tree/{revision}", "评审包提交号不一致")
    return dict(commit=revision, checked_files=len(hashes))


def arguments(key, data):
    current = ["--system", data / "upgrade.json"]
    if key in RULES:
        return ["topology", "--system", data / (key + ".json"), "--strict"]
    if key == "compare":
        return ["compare", *current, "--baseline", data / "uart.json", "--strict"]
    constraint = "uart-pins.json" if key == "solve" else "uart-blocked.json"
    return ["solve", *current, "--constraints", data / constraint]


def verify_files(key, run):
    expected = EXPORTS.get(key, TOPOLOGY)
    actual = {p.name for p in run.iterdir()}
    require(actual == expected, f"缺失 {sorted(expected-actual)}，多出 {sorted(actual-expected)}")
    for name in expected:
        path = run / name
        require(path.is_file() and path.stat().st_size, f"文件为空或无法读取 {name}")
        if name.endswith(".json"):
            read(path)
        elif name.endswith(".html"):
            require("<html" in path.read_text(encoding="utf8").lower(), f"报告格式错误 {name}")
    return sorted(actual)


def verify_solution(run, data):
    result = read(run / "solution.json")
    require(result["status"] == "solved" and result["changed"] == 2, "改动数量异常")
    require(read(run / "solved.json")["wires"] == read(data / "rewired.json")["wires"], "接线与预期不符")
    rows = read(run / "topology.json")["review"]
    require(len(rows) == 4 and all(r["status"] == "no_conflict" for r in rows), "应有 4 组复验且均未见冲突")
    with (run / "wiring.csv").open(encoding="utf-8-sig", newline="") as csvfile:
        records = list(csv.DictReader(csvfile))
    expected = read(data / "rewired.json")["wires"]
    require(result.get("added") == 0 and result.get("wires") == expected
            and read(run / "topology.json").get("wires") == expected, "求解与复验接线不一致")
    signals = [("POWER GND", "POWER GND"), ("UART RX", "UART TX"),
               ("UART TX", "UART RX"), ("POWER SOURCE", "POWER SINK")]
    mapping, sheet = [], []
    for i, ((left, right), roles) in enumerate(zip(expected, signals), 1):
        previous = ["comm", "J1", str(i)]
        keep = i in (1, 4)
        mapping.append(dict(left=left, previous=previous, right=right, signals=list(roles),
                            action="keep" if keep else "move", locked=keep))
        sheet.append(["/".join(left), roles[0], "/".join(previous), "/".join(right), roles[1],
                      "保留" if keep else "换针", "是" if keep else "否"])
    require(result.get("mapping") == mapping, "逐针映射与原接点、角色或锁定状态不符")
    columns = ["左端", "左端信号", "原对端", "新对端", "右端信号", "动作", "锁定"]
    require(records == [dict(zip(columns, row)) for row in sheet], "接线表针脚、角色、动作或锁定状态异常")


def verify(key, run, data):
    if key in RULES:
        rows = read(run / "topology.json")["review"]
        issues = [r for r in rows if r["status"] != "no_conflict"]
        found = sorted(f["code"] for r in issues for f in r["findings"])
        state = "unknown" if key == "i2c-addr-incomplete" else "error"
        require(found == RULES[key] and all(r["status"] == state for r in issues), f"实际规则 {found}")
        if key == "upgrade":
            endpoints = {f["code"]: sorted(row["endpoints"]) for row in issues for f in row["findings"]}
            require(endpoints == {code: [["comm", "J1", pin], ["main", "J1", pin]]
                                  for code, pin in (("UART-02", "2"), ("UART-01", "3"))},
                    "原线束的 UART 冲突端点不符")
        if key == "power-budget":
            text = issues[0]["findings"][0]["reason"]
            require("550 mA" in text and "缺口 50 mA" in text, "电流预算异常")
        if key == "i2c-addr-conflict":
            require("0x48" in issues[0]["findings"][0]["reason"], "地址异常")
    elif key == "blocked":
        result = read(run / "solution.json")
        require(result["status"] == "unsatisfiable" and result.get("lock_conflicts") == [
            {"left": ["main", "J1", "2"], "right": ["comm", "J1", "2"], "signals": ["UART RX", "UART RX"]}
        ] and "wires" not in result, "锁定冲突应明确定位到第 2 针的两个 RX，不能生成接线")
    else:
        verify_solution(run, data)
        if key == "compare":
            eco = read(run / "eco.json")
            counts = Counter(p["kind"] for p in eco["pins"])
            require(counts == {"modified": 4, "added": 8} and len(eco["wires"]["affected"]) == 2
                    and eco["baseline"]["status"] == "no_conflict" and eco["reuse"]["status"] == "error"
                    and eco["target"]["status"] == "error" and eco["plan"]["status"] == "solved",
                    "改版差异或三种接线的审查结论异常")


def run_case(command, data, dest, case):
    key, title, expected, code = case
    folder = dest / key
    log = dest / (key + ".log")
    row = dict(case=key, title=title, expected=expected, expected_code=code,
               exit_code=None, files=[], passed=False, log=log.name)
    try:
        proc = subprocess.run([*command, *arguments(key, data)], cwd=ROOT, capture_output=True,
                              encoding="utf8", env={**os.environ, "EEMIND_OUTPUT_DIR": str(folder)}, timeout=45)
        row["exit_code"] = proc.returncode
        log.write_text(proc.stdout + proc.stderr, encoding="utf8")
        require(proc.returncode == code, f"退出码应为 {code}，实际为 {proc.returncode}")
        run, = folder.iterdir()
        row["files"] = verify_files(key, run)
        verify(key, run, data)
        report = {"solve": "solution", "blocked": "solution", "compare": "eco"}.get(key, "topology")
        row["report"] = (run / (report + ".html")).relative_to(dest).as_posix()
        row["passed"] = True
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        row["error"] = str(exc)
        with log.open("a", encoding="utf8") as file:
            file.write(f"\n{type(exc).__name__}: {exc}\n")
    return row


def validate_crossed(good, bad):
    require(good["status"] == "ok" and bad["status"] == "conflict" and bad["counts"] == {"conflict": 2},
            "接反副本未定位两个冲突")
    require(good["matrix"] == bad["matrix"] and good["matrix"]["status"] == "ok"
            and good["pinmap"] == bad["pinmap"] and good["pinmap"], "接线改变了配置或预期映射")
    for report, reverse in ((good, False), (bad, True)):
        pins = {pin["pin"]: pin for pin in report["pins"]}
        require(set(pins) == {"PA9", "PA10"} and len(report["pins"]) == 2, "串口引脚集合不符")
        for pin, target, crossed in (("PA9", "2", "3"), ("PA10", "3", "2")):
            row = pins[pin]
            peers = [ep for ep in row["reached"] if ep[0] == "comm"]
            require(row["targets"] == [["comm", "J1", target]]
                    and peers == [["comm", "J1", crossed if reverse else target]]
                    and row["status"] == ("conflict" if reverse else "ok")
                    and (not reverse or "PIN-04" in row["reason"]), f"{pin} 实际端点与独立预期不符")


def cube_replay(command, data, dest):
    """Hold the project fixed while changing only the system manifest."""
    p8 = data.parent / "p8"
    evidence = ["--snapshots", p8 / "p8-boards.json"]
    maps = []
    for case, name, code in (("normal", "p8-normal", 0), ("swapped", "p8-e2e-workbench", 2)):
        output = dest / "cubemx" / case
        proc = subprocess.run([*command, "cubemx", "--ioc", p8 / "host.ioc", "--strict",
                               "--system", p8 / (name + ".json"), *evidence], cwd=ROOT, capture_output=True,
                              encoding="utf8", timeout=45, env=dict(os.environ, EEMIND_OUTPUT_DIR=str(output)))
        require(proc.returncode == code, proc.stdout + proc.stderr)
        folder, = output.iterdir()
        report = read(folder / "cubemx.json")
        expected = {"ok": 4} if code == 0 else {"ok": 2, "conflict": 2}
        require(report["counts"] == expected, "CubeMX 统计不符")
        require({p["pin"] for p in report["pins"] if p["status"] == "conflict"}
                == ({"PA9", "PA10"} if code else set()), "CubeMX 串口定位错误")
        mapping = read(folder / "pinmap.json")
        require(mapping == report["pinmap"] and len(mapping["bindings"]) == 4, "CubeMX 映射不完整")
        maps.append(mapping)
        folder.rename(output / "report")
    require(maps[0] == maps[1], "线束变化影响预期映射")
    output = dest / "cubemx" / "remap"
    proc = subprocess.run([*command, "cubemx", "--matrix-only", "--strict", "--ioc",
                           data.parent / "p95/remap-conflict.ioc"], cwd=ROOT, capture_output=True,
                          encoding="utf8", timeout=45, env=dict(os.environ, EEMIND_OUTPUT_DIR=str(output)))
    require(proc.returncode == 2, "F103 重映射冲突未拦截")
    folder, = output.iterdir()
    report = read(folder / "cubemx.json")
    rows = report["matrix"]["pins"]
    require({r["pin"] for r in rows if any(i["code"] == "MUX-06" for i in r["issues"])}
            == {"PB6", "PA10"} and not (folder / "pinmap.json").exists(), "F103 重映射证据不符")
    folder.rename(output / "report")
    # Recheck the generated copy with a second invocation and the original board evidence.
    base = dest / "cubemx" / "repair"
    source = data.parent / "p95/remap-conflict.ioc"
    args = ["cubemx", "--repair-mux", "--strict", "--ioc", source, "--system", p8 / "p8-normal.json", *evidence]

    def execute(name, code, params):
        target = base / name
        result = subprocess.run([*command, *params], cwd=ROOT, capture_output=True, encoding="utf8",
                                timeout=45, env=dict(os.environ, EEMIND_OUTPUT_DIR=str(target)))
        require(result.returncode == code, result.stdout + result.stderr)
        folder, = target.iterdir()
        directory = target / "report"
        folder.rename(directory)
        return directory

    preview = execute("preview", 0, args)
    plan = read(preview / "muxrepair.json")
    require(plan["moved"] == 1 and plan["changes"][0]["proposed"] == "PA9"
            and not (preview / "repaired.ioc").exists(), "修复预览异常")
    blocked = execute("locked", 2, args + ["--lock-pin", "PB6", "--lock-pin", "PA10"])
    require(not (blocked / "repaired.ioc").exists(), "锁定冲突仍生成了副本")
    applied = execute("applied", 0, args + ["--apply", "--confirm", "--preview-id", plan["preview_id"]])
    mapping = applied / "targets.json"
    require(read(mapping) == {"PA9": ["comm", "J1", "2"], "PA10": ["comm", "J1", "3"]},
            "移动后的目标映射不符合预期")
    replay = execute("recheck", 0, ["cubemx", "--targets", mapping, "--strict", "--ioc", applied / "repaired.ioc",
                                    "--system", p8 / "p8-normal.json", *evidence])
    require(read(replay / "cubemx.json")["counts"] == {"ok": 2}, "修复副本回读检查失败")
    # Change only the two remote terminals. Keep the approved .ioc and expected endpoints fixed.
    system = read(p8 / "p8-normal.json")
    comm = [wire for wire in system["wires"] if wire[1][:2] == ["comm", "J1"] and wire[1][2] in ("2", "3")]
    require(len(comm) == 2 and {wire[1][2] for wire in comm} == {"2", "3"}, "串口反例缺少两个独立端点")
    comm[0][1], comm[1][1] = comm[1][1], comm[0][1]
    swapped = base / "crossed.json"
    swapped.write_text(json.dumps(system, ensure_ascii=False, indent=2), encoding="utf8")
    negative = execute("crossed", 2, ["cubemx", "--targets", mapping, "--strict", "--ioc",
                                      applied / "repaired.ioc", "--system", swapped, *evidence])
    validate_crossed(read(replay / "cubemx.json"), read(negative / "cubemx.json"))
    board = data.parent / "p97"
    official = execute("board", 0, ["cubemx", "--matrix-only", "--strict", "--ioc", board])
    report = read(official / "cubemx.json")
    require(report["counts"] == {"ok": 9} and report["model"] == "STM32G071RBTx"
            and report["virtual"] == ["VP_SYS_VS_Systick"], "ST 板级配置复验失败")
    unchanged = execute("board-original", 0, ["cubemx", "--repair-mux", "--strict", "--ioc", board])
    plan = read(unchanged / "muxrepair.json")
    require(plan["status"] == "unchanged" and len(plan["locked"]) == 9
            and not (unchanged / "repaired.ioc").exists(), "ST 板级锁定或原始配置异常")
    return {"normal": 4, "swapped": 2}


def check_units(folder):
    report = read(folder / "report/datasheet_extract.json")
    rows = [c for c in report["candidates"] if c["doc_id"] == "TEST-UNITS"]
    expected = [("ready", 350, "mA", "accepted"), ("precision_limit", .4, "mA", "blocked"),
                ("absolute_maximum_only", [-.3, 30], "V", "blocked"),
                ("missing_data", [3.1, 3.5], "V", "blocked")]
    actual = [(c["status"], c["normalized_value"], c["normalized_unit"], c["decision"]) for c in rows]
    require(actual == expected and report["overall_status"] == "conflict"
            and len(report["decision_errors"]) == 3, "资料换算或写入拦截结果错误")
    require(all((folder / f"report/datasheet_extract.{ext}").stat().st_size for ext in ("csv", "html")),
            "缺少资料复验报告")
    old = {row["id"]: "accept" for row in rows}
    require(read(folder / "decisions.json") == old, "决定文件与原候选不符")
    changed = read(folder / "system.json")
    changed["datasheets"][0]["parameters"][0]["max"] = .9
    require(read(folder / "changed.json") == changed, "过期决定对照输入有误")
    stale = read(folder / "stale/datasheet_extract.json")
    revised = [row for row in stale["candidates"] if row["doc_id"] == "TEST-UNITS"]
    require(len(revised) == 4 and revised[0]["normalized_value"] == 900
            and stale["overall_status"] == "conflict" and stale["counts"]["accepted"] == 0
            and all(row["decision"] == "pending" and row["id"] not in old for row in revised)
            and len(stale["decision_errors"]) == 4
            and all(any(key in msg for msg in stale["decision_errors"]) for key in old),
            "过期决定未全部失效")
    return dict(accepted=1, blocked=3, stale=4)


def units_replay(command, data, dest):
    p8 = data.parent / "p8"
    folder = dest / "units"
    folder.mkdir()
    spec = read(p8 / "p8-normal.json")
    spec["datasheets"] = read(p8 / "units-excerpt.json")
    system, decisions = folder / "system.json", folder / "decisions.json"
    system.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf8")
    preview = folder / "preview"
    cmd = [*command, "datasheet", "--system", system, "--snapshots", p8 / "p8-boards.json"]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, encoding="utf8", timeout=45,
                          env=dict(os.environ, EEMIND_OUTPUT_DIR=str(preview)))
    require(proc.returncode == 0, "资料预提取失败")
    first, = preview.iterdir()
    rows = read(first / "datasheet_extract.json")["candidates"]
    keys = {row["id"]: "accept" for row in rows if row["doc_id"] == "TEST-UNITS"}
    require(len(keys) == 4, "未取得四项资料决定编号")
    decisions.write_text(json.dumps(keys), encoding="utf8")
    output = folder / "output"
    proc = subprocess.run([*cmd, "--decisions", decisions, "--strict"], cwd=ROOT, capture_output=True, encoding="utf8",
                          timeout=45, env=dict(os.environ, EEMIND_OUTPUT_DIR=str(output)))
    require(proc.returncode == 2, "资料错误决策未按预期拦截")
    run, = output.iterdir()
    run.rename(folder / "report")
    # Replay the original decisions verbatim against one changed electrical value.
    changed = folder / "changed.json"
    spec["datasheets"][0]["parameters"][0]["max"] = .9
    changed.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf8")
    proc = subprocess.run([*command, "datasheet", "--system", changed, "--snapshots", p8 / "p8-boards.json",
                           "--decisions", decisions, "--strict"], cwd=ROOT, capture_output=True, encoding="utf8",
                          timeout=45, env=dict(os.environ, EEMIND_OUTPUT_DIR=str(output)))
    require(proc.returncode == 2, "过期决定未按预期拦截")
    run, = output.iterdir()
    run.rename(folder / "stale")
    return check_units(folder)


def extended_checks(command, data, dest):
    """Run offline checks independently of the seven original cases."""
    python = [sys.executable, "-B", "-X", "utf8"]
    entry = [ROOT / "tools/six_board.py"] if sys.flags.isolated else ["-m", "tools.six_board"]
    proc = subprocess.run([*python, *entry, "--snapshots", data / "boards.json"],
                          cwd=ROOT, capture_output=True, encoding="utf8", timeout=45)
    require(proc.returncode == 0, proc.stderr or "六板复验失败")
    six = json.loads(proc.stdout)
    require(six["cases"]["preview"]["codes"] == ["PT-MISSING-LOAD"], "负载缺失未保留")
    sample = read(data / "p7-e2e-harness.json")
    sample["power_tree"] = {
        "sources": [dict(id="SRC", board="main", net="VCC_3V3", voltage_v=3.3, max_current_ma=10)],
        "loads": [dict(id="L", board="main", net="VCC_3V3", load_ma=900)],
    }
    path = dest / "overload.json"
    path.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf8")
    out = dest / "strict-production"
    result = subprocess.run([*command, "manufacture", "--strict", "--system", path,
                             "--snapshots", data / "p7-e2e-boards.json"], cwd=ROOT,
                            env=dict(os.environ, EEMIND_OUTPUT_DIR=str(out)),
                            capture_output=True, encoding="utf8", timeout=45)
    (dest / "production.log").write_text(result.stdout + result.stderr, encoding="utf8")
    require(result.returncode == 2 and "PT-OVERLOAD" in result.stdout, "过载未被正确拦截")
    require(not any(p.is_file() for p in out.rglob("*")), "拦截后仍生成生产文件")
    robot_entry = [ROOT / "tools/robot_check.py"] if sys.flags.isolated else ["-m", "tools.robot_check"]
    robot = dest / "robot"
    proc = subprocess.run([*python, *robot_entry, "--out", robot], cwd=ROOT, capture_output=True,
                          encoding="utf8", timeout=45)
    require(proc.returncode == 0, proc.stderr or "机器人复验失败")
    audit = read(robot / "report.json")
    require(audit["status"] == "incomplete" and "PT-GND-SHORT" in audit["injected"]["swap_supply"]["codes"]
            and (robot / "index.html").stat().st_size, "机器人报告异常")
    return dict(cubemx=cube_replay(command, data, dest), units=units_replay(command, data, dest),
                robot_revision=audit["revision"], six_board=six, production={"code": result.returncode, "files": 0}, passed=True)


def walkthrough(records):
    evidence = {r["case"]: r["report"] for r in records if r["passed"]}
    if not {"upgrade", "solve", "blocked"} <= evidence.keys():
        return '<p class="error">主案例证据不完整，请查看下方失败项及日志。</p>'
    steps = [("upgrade", "旧线束", "第 2 针两端都是 RX，第 3 针两端都是 TX。"),
             ("solve", "锁住电源和地", "通信板第 2、3 针互换，四组复验未见冲突。"),
             ("blocked", "再锁第 2 针", "两个 RX 被固定在一起。无解，不生成接线表。")]
    links = "".join(f'<a href="{escape(evidence[key])}"><span>0{i}　{title}</span>{text}</a>'
                    for i, (key, title, text) in enumerate(steps, 1))
    csv_path = Path(evidence["solve"]).with_name("wiring.csv").as_posix()
    return (f'<div class="steps">{links}</div><a href="{escape(csv_path)}" download>'
            '下载第 2 步逐针接线表 CSV</a>')


def render(records, mode, stamp, extra):
    passed = sum(r["passed"] for r in records)
    rows = []
    for i, r in enumerate(records, 1):
        ok = r["passed"]
        state = "pass" if ok else "fail"
        report = (f'<a href="{escape(r["report"])}">查看报告 ↗</a>' if ok else "")
        note = "" if ok else f'<div class="error">{escape(r["error"])}</div>'
        code = r["exit_code"] if r["exit_code"] is not None else "—"
        rows.append(f"""<tr class="{state}"><td><span class="num">{i:02}</span>{escape(r["title"])}</td>
          <td>{escape(r["expected"])}{note}</td><td>{code} / {r["expected_code"]}</td>
          <td><b>{'通过' if ok else '失败'}</b></td>
          <td>{report}<a href="{escape(r['log'])}">日志</a></td></tr>""")
    template = Template((ROOT / "tools/judge.html").read_text(encoding="utf8"))
    if extra["passed"]:
        detail = """<p>器件资料 · 合成样例中的四项参数均请求接受。0.35 A 换算为 350 mA，另三项被拦截。未写入工程。
        <a href="units/report/datasheet_extract.html">查看换算与拦截依据</a> ·
        <a href="units/system.json">输入清单</a> · <a href="units/decisions.json">四项决定</a></p>
        <p>旧决定复验 · 仅把上限从 350 mA 改为 900 mA，沿用原决定。四项均需重新确认，接受 0 项。
        <a href="units/stale/datasheet_extract.html">查看过期决定</a> ·
        <a href="units/changed.json">修改后的输入</a></p>
        <p>STM32CubeMX · 用同一份示例配置核对两套接线。预期映射一致，接反时定位 PA9 和 PA10。
        <a href="cubemx/normal/report/cubemx.html">正常接线</a> ·
        <a href="cubemx/swapped/report/cubemx.html">串口接反</a></p>
        <p>STM32F103 · PB6 和 PA10 分别支持 USART1 的发送和接收，但要求两种互斥的重映射。
        <a href="cubemx/remap/report/cubemx.html">查看复用冲突 ↗</a></p>
        <p>ST NUCLEO-G071RB 板级配置 · EEMind 离线核对 9 个物理引脚和 1 个虚拟资源。
        <a href="cubemx/repair/board/report/cubemx.html">官方模板</a> ·
        <a href="cubemx/repair/board-original/report/muxrepair.html">锁定状态</a></p>
        <p>引脚重分配 · 只移动 TX，沿用现有网表和线束复查。锁住两针后无解。
        <a href="cubemx/repair/preview/report/muxrepair.html">预览</a> ·
        <a href="cubemx/repair/locked/report/muxrepair.html">锁定反例</a> ·
        <a href="cubemx/repair/applied/report/muxrepair.html">副本</a> ·
        <a href="cubemx/repair/recheck/report/cubemx.html">复查</a></p>
        <p>保持副本和目标映射不变，只对调通信板 J1 的第 2、3 针。芯片矩阵仍通过，PA9 到达第 3 针，PA10 到达第 2 针，两项均报 PIN-04。
        <a href="cubemx/repair/crossed/report/cubemx.html">副本接反对照</a> ·
        <a href="cubemx/repair/crossed.json">接反清单</a> ·
        <a href="cubemx/repair/applied/report/targets.json">保持不变的目标映射</a></p>
        <p><a href="robot/index.html">循迹机器人 · 查看逐针核对与三个故障反例 ↗</a></p>
        <p>两块真实开源 PCB，60 个封装。实际线束与负载待核实，复验通过仅表示工具行为符合预期。</p>
        <p>六板快照与基线一致。改版影响 2 根线，修复预览消除了串口冲突，负载仍待核实。</p>
        <p>向独立线束案例注入过载，严格制造返回 2，写出 0 个生产文件。
        <a href="overload.json">查看输入</a> · <a href="production.log">拦截日志</a></p>"""
    else:
        detail = f'<p class="error">扩展复验失败 · {escape(extra["error"])}</p>'
    if extra.get("bundle"):
        mode += f" · {extra['bundle']['commit'][:12]} · 已核对 {extra['bundle']['checked_files']} 个随包文件"
    return template.substitute(walkthrough=walkthrough(records), extra=detail, outcome="通过" if extra["passed"] else "失败", rows="\n".join(rows), mode=escape(mode), stamp=stamp,
                               total=len(records), passed=passed, failed=len(records)-passed,
                               status="pass" if passed == len(records) and extra["passed"] else "fail",
                               exports=sum(len(r["files"]) for r in records if r["passed"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, help="Test a locally built EEMind.exe instead of the checkout")
    parser.add_argument("--verify-bundle", action="store_true", help="Check extracted contest files first")
    parser.add_argument("--open", action="store_true", help="Open the local HTML summary after testing")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    exe = args.exe.resolve() if args.exe else None
    bundle = None
    if args.verify_bundle:
        try:
            bundle = verify_bundle(ROOT, exe)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"评审包核验失败，请将原 ZIP 解压至新目录后再试。{exc}")
            return 1
    command = [exe] if exe else [sys.executable, "-X", "utf8", "-m", "eemind"]
    data = (exe.parent if exe else ROOT) / "examples/phase2"
    now = datetime.now()
    dest = args.out.resolve() / now.strftime("judge-%Y%m%d-%H%M%S-%f")
    dest.mkdir(parents=True)
    records = []
    for case in CASES:
        row = run_case(command, data, dest, case)
        records.append(row)
        print("PASS" if row["passed"] else "FAIL", row["case"], row.get("error", ""), flush=True)
    (dest / "summary.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf8")
    try:
        extra = extended_checks(command, data, dest)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        extra = dict(passed=False, error=str(exc))
    if bundle:
        extra["bundle"] = bundle
    (dest / "extended.json").write_text(json.dumps(extra, ensure_ascii=False, indent=2), encoding="utf8")
    print("PASS" if extra["passed"] else "FAIL", "extended", extra.get("error", ""))
    report = dest / "index.html"
    report.write_text(render(records, "Windows 便携版" if exe else "Python 源码",
                             now.strftime("%Y-%m-%d %H:%M:%S"), extra), encoding="utf8")
    print("验收报告", report)
    if args.open:
        try:
            if not webbrowser.open(report.as_uri()):
                print("请用浏览器打开上述文件")
        except (OSError, webbrowser.Error):
            print("请用浏览器打开上述文件")
    passed = sum(r["passed"] for r in records)
    print(f"{passed}/{len(records)} 个案例通过")
    return int(passed != len(records) or not extra["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
