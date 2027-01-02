"""Treat submitted ZIPs as data. Replay only trusted local code and public fixtures."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZipFile

if __package__:
    from .build import BASE, ROOT, cases
    from .record import command, TASKS
else:
    from build import BASE, ROOT, cases
    from record import command, TASKS

MANIFEST = "c7b1204fd068e8298e9d92fd2b6f5fb4def0fb7f6254c84003bdda601a46f5af"
MODES = "topology solve solve topology topology topology topology topology topology powertree powertree powertree solve solve datasheet datasheet compare compare ask solve".split()
EXITS = [2,0,2,2,2,2,2,2,3,2,0,3,2,3,3,2,2,0,0,2]
MEMBER = re.compile(r"run/(T[0-9]{2})/([0-9]{3})/(start\.json|result\.json|out/[a-z0-9-]+/[a-z0-9_-]+\.json)")


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return data


def load(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)


def evidence(path):
    if path.stat().st_size > 16000000:
        raise ValueError("Archive too large")
    rows = {}
    with ZipFile(path) as z:
        if len(z.infolist()) > 1000 or sum(m.file_size for m in z.infolist()) > 32000000:
            raise ValueError("Archive limit")
        for m in z.infolist():
            name = m.filename
            match = MEMBER.fullmatch(name)
            if name in rows or m.file_size > 4000000 or not (
                name in ("manifest.json", "answers.json") or match and match[1] in TASKS
            ):
                raise ValueError("Unexpected archive member")
            rows[name] = z.read(m)
    if sha256(rows["manifest.json"]).hexdigest() != MANIFEST:
        raise ValueError("Different test manifest")
    return rows


def citation(answer, files):
    try:
        name, pointer = answer["cite"].split("#/", 1)
        obj = load(files[name])
        for token in pointer.split("/"):
            key = token.replace("~1", "/").replace("~0", "~")
            if isinstance(obj, list):
                if not re.fullmatch("0|[1-9][0-9]*", key):
                    return False
                obj = obj[int(key)]
            elif isinstance(obj, dict):
                obj = obj[key]
            else:
                return False
        return isinstance(answer["answer"], str) and bool(answer["answer"].strip())
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        return False


def replay(home, task, inputs, mode, code):
    folder = home/"cases"/task
    folder.mkdir(parents=True)
    for key, data in inputs.items():
        (folder/(key+".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    out = home/"out"/task
    args = command(task, mode)
    run = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "eemind", *args],
                         cwd=home, timeout=90, capture_output=True,
                         env={**os.environ, "PYTHONPATH": str(ROOT), "EEMIND_OUTPUT_DIR": str(out)})
    files = {p.name: p.read_bytes() for p in out.glob("*/*") if p.is_file()}
    if run.returncode != code or not files:
        raise RuntimeError(f"Local replay failed for {task}: {run.returncode}")
    return args, files


def verify(path):
    rows = evidence(path)
    answers = load(rows["answers.json"])
    if set(answers) != set(TASKS):
        raise ValueError("Wrong answer set")
    results = []
    nonces = set()
    with tempfile.TemporaryDirectory() as tmp:
        for (task, inputs), mode, code in zip(cases(), MODES, EXITS, strict=True):
            args, files = replay(Path(tmp), task, inputs, mode, code)
            expected = {k: sha256(v).hexdigest() for k, v in files.items()}
            attempts = sorted({p.split("/")[2] for p in rows if p.startswith(f"run/{task}/")})
            if attempts != [f"{i+1:03}" for i in range(len(attempts))]:
                raise ValueError("Attempt gap")
            matched = []
            for attempt in attempts:
                prefix = f"run/{task}/{attempt}/"
                start = load(rows[prefix+"start.json"])
                if start["nonce"] in nonces:
                    raise ValueError("Duplicate attempt")
                nonces.add(start["nonce"])
                result = load(rows.get(prefix+"result.json", b"{}"))
                reports = [p for p in rows if p.startswith(prefix+"out/")]
                actual = {p.split("/")[-1]: rows[p] for p in reports}
                if (all(result.get(k) == v for k, v in start.items()) and
                    start["task"] == task and start["manifest"] == MANIFEST and
                    start["args"] == args and result.get("exit") == code and
                    result.get("files") == expected and len(actual) == len(reports) and
                    actual == {k: v for k, v in files.items() if k.endswith(".json")}):
                    matched.append(attempt)
            answer = answers[task]
            cited = (answer.get("attempt") in matched and type(answer.get("exit")) is int and
                     answer["exit"] == code and citation(answer, files))
            results.append(dict(task=task, first="001" in matched, matched=matched,
                                attempts=len(attempts), citation=cited, exports=len(files)))
    return dict(base=BASE, sha256=sha256(path.read_bytes()).hexdigest(),
                identity_verified=False, semantic_review="manual", tasks=results,
                first=sum(r["first"] for r in results), citations=sum(r["citation"] for r in results),
                exports=sum(r["exports"] for r in results if r["first"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    result = verify(parser.parse_args().archive)
    print(json.dumps(result, indent=2))
    sys.exit(int(result["first"] != 20 or result["citations"] != 20))
