"""Independent local replay. Read returned ZIP entries as data only, never extract them."""
import argparse
from io import BytesIO
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

if __package__:
    from . import agent
else:
    import agent

TASKS = {
    'T1': ('upgrade', 'upgrade', None, 2, dict(rules=['UART-02', 'UART-01'], pins=[2, 3])),
    'T2': ('solve', 'upgrade', 'uart-pins', 0, dict(right=[1, 3, 2, 4], changed=2, verified=4)),
    'T3': ('blocked', 'upgrade', 'uart-blocked', 2, dict(status='unsatisfiable', pin=2, wiring=False)),
    'T4': ('power-budget', 'power-budget', None, 2, dict(required=550, limit=500, shortfall=50)),
    'T5': ('i2c-addr-conflict', 'i2c-addr-conflict', None, 2,
           dict(address=72, devices=['sensor_a/U1', 'sensor_b/U1'])),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parse(raw):
    def unique(items):
        obj = dict(items)
        require(len(obj) == len(items), '重复 JSON 字段')
        return obj
    data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique)
    require(isinstance(data, dict), '需要 JSON 对象')
    return data


def read_zip(path):
    with ZipFile(path) as z:
        entries = z.infolist()
        require(len(entries) <= 100 and sum(f.file_size for f in entries) <= 8_000_000, '证据包过大')
        require(len(set(z.namelist())) == len(entries), '重复文件名')
        files = {f.filename: z.read(f) for f in entries}
    manifest = parse(files.pop('manifest.json'))
    require(manifest.pop('evidence') == {n: agent.digest(v) for n, v in files.items()}, '文件摘要不符')
    require(manifest == agent.provenance(), '版本或输入不一致')
    return files


def reference(folder):
    # Only this trusted checkout and fixed arguments are used for replay.
    sys.path.insert(0, str(agent.ROOT))
    try:
        from tools import judge
    finally:
        sys.path.pop(0)
    values = {}
    for task, (key, system, scope, code, facts) in TASKS.items():
        argv = agent.command('solve' if scope else 'topology', system, scope)
        require(agent.record(agent.ROOT, folder, task, argv) == code, f'{task} 本地复跑失败')
        d = folder / task
        output, = (d / 'out').iterdir()
        names = judge.verify_files(key, output)
        judge.verify(key, output, agent.ROOT / 'examples/phase2')
        values[task] = dict(argv=argv, code=code, facts=facts, folder=output.name,
                            exports={n: agent.normalized((output / n).read_bytes()) for n in names},
                            log=(d / 'stdout.txt').read_bytes())
    return values


def evaluate(files, refs):
    answers = parse(files['answers.json'])
    names = [answers[k] for k in ('provider', 'model', 'agent')]
    require(all(isinstance(v, str) and v.strip() and v.isprintable() and len(v) <= 120 for v in names),
            '身份字段为空或格式无效')
    results = {}
    seen = {'answers.json'}
    previous = None
    for task, ref in refs.items():
        head = task + '/'
        meta = parse(files[head + 'command.json'])
        seen.update(head + n for n in ('command.json', 'stdout.txt', 'stderr.txt'))
        require(meta['task'] == task and meta['argv'] == ref['argv'], task + ' 命令不符')
        require(re.fullmatch(r'3\.\d+\.\d+', meta['python']), task + ' Python 版本无效')
        start, end = (datetime.fromisoformat(meta[k]) for k in ('started', 'ended'))
        require(start.tzinfo and end.tzinfo and start <= end and (previous is None or previous <= start),
                task + ' 时间或顺序无效')
        previous = end
        require(type(meta['exit_code']) is int and meta['exit_code'] == ref['code'], task + ' 退出码不符')
        require(not files[head + 'stderr.txt'], task + ' 有错误输出')
        roots = {n.split('/')[2] for n in files if n.startswith(head + 'out/')}
        require(len(roots) == 1, task + ' 输出目录数量异常')
        run = roots.pop()
        require(re.fullmatch(ref['folder'].split('-')[0] + r'-\d{8}-\d{6}-\d{6}', run),
                task + ' 输出目录名错误')
        expected_log = ref['log'].replace(ref['folder'].encode(), run.encode())
        require(agent.normalized(files[head + 'stdout.txt']) == expected_log, task + ' 终端日志与复跑不符')
        for n, expected in ref['exports'].items():
            path = head + 'out/' + run + '/' + n
            require(agent.normalized(files[path]) == expected, task + ' 复跑文件不符 ' + n)
            seen.add(path)
        reply = answers.get(task)
        require(isinstance(reply, dict), task + ' 缺少回答')
        misses = [k for k, v in ref['facts'].items()
                  if k not in reply or agent.json_bytes(reply[k]) != agent.json_bytes(v)]
        note = reply.get('note')
        if not isinstance(note, str) or not note.strip() or not any(n in note for n in ref['exports']):
            misses.append('note')
        results[task] = dict(exit_code=ref['code'], files=len(ref['exports']), discrepancies=misses)
    require(set(files) == seen, '发现未声明的额外产物')
    return dict(provider=names[0], model=names[1], agent=names[2], tasks=results,
                cli_replayed=len(results), answers_matching=sum(not r['discrepancies'] for r in results.values()),
                identity_verified=False, review='需人工核实厂商、实际会话和工程建议，不自动计入厂商数')


def frozen_review(parent):
    """Only the committed P13.1 review kit is executable. Submitted ZIPs stay data."""
    raw = (agent.HERE / 'P13-review.zip').read_bytes()
    require(agent.digest(raw) == 'e1648d7d425ced3a8dadcb345db7e4a6e35e43550fc4bb401bfa379c3bd81d51',
            'P13.1 复核包摘要不符')
    with ZipFile(BytesIO(raw)) as archive:
        archive.extractall(parent)
    return Path(parent) / 'P13-review'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('zip', nargs='+', type=Path)
    args = parser.parse_args()
    if agent.ROOT != agent.HERE:
        with TemporaryDirectory() as tmp:
            kit = frozen_review(tmp)
            cmd = [sys.executable, '-B', '-E', '-s', '-X', 'utf8', 'verify.py']
            return subprocess.run(cmd + [str(p.resolve()) for p in args.zip], cwd=kit).returncode
    ok = True
    with TemporaryDirectory() as tmp:
        refs = reference(Path(tmp))
        for path in args.zip:
            try:
                report = evaluate(read_zip(path), refs)
                report['archive_sha256'] = agent.digest(path.read_bytes())
                print(json.dumps(report, ensure_ascii=False, indent=2))
                ok &= report['answers_matching'] == len(TASKS)
            except (OSError, KeyError, ValueError, TypeError, RuntimeError, BadZipFile) as exc:
                print(f'{path.name} 证据复核失败：{exc}', file=sys.stderr)
                ok = False
    return int(not ok)


if __name__ == '__main__':
    sys.exit(main())
