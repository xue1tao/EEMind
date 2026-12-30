"""Record one agent-selected offline command at a time. No model calls or signing."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile

BASE = 'b9376b0f5eb0ab73718f6bcc4a3ab26000c119d4'
TASKS = ('T1', 'T2', 'T3', 'T4', 'T5')
SYSTEMS = ('upgrade', 'power-budget', 'i2c-addr-conflict')
SCOPES = ('uart-pins', 'uart-blocked')
PREFIX = ['python', '-B', '-X', 'utf8', '-m', 'eemind']
HERE = Path(__file__).resolve().parent
ROOT = HERE if (HERE / 'eemind').is_dir() else HERE.parent
RUN = HERE / 'run'


def digest(data):
    return sha256(data).hexdigest()


def normalized(data):
    return data.replace(b'\r\n', b'\n')


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode()


def inputs(root):
    files = [p for p in (root / 'eemind').rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    files += [root / 'examples/phase2' / (n + '.json') for n in (*SYSTEMS, *SCOPES, 'boards')]
    return {p.relative_to(root).as_posix(): digest(normalized(p.read_bytes())) for p in sorted(files)}


def provenance():
    hashes = inputs(ROOT)
    if digest(json_bytes(hashes)) != BASE_HASH:
        raise ValueError('工程输入或运行代码已变化，请重新解压官方测试包。')
    return dict(baseline=BASE, files=hashes, protocol='P13.1')


def command(mode, system, scope=None):
    prefix = 'examples/phase2/'
    if mode not in ('solve', 'topology') or system not in SYSTEMS or (scope and scope not in SCOPES):
        raise ValueError('只允许测试包内的离线任务')
    if (mode == 'solve') != bool(scope):
        raise ValueError('仅 solve 需要 --constraints')
    args = [*PREFIX, mode, '--system', prefix + system + '.json', '--snapshots', prefix + 'boards.json']
    if scope:
        args += ['--constraints', prefix + scope + '.json']
    return [*args, '--strict']


def record(root, run, task, argv):
    folder = run / task
    folder.mkdir(parents=True, exist_ok=False)
    out = (folder / 'out').resolve()
    start = datetime.now().astimezone().isoformat()
    proc = subprocess.run([sys.executable, *argv[1:]], cwd=root, capture_output=True, timeout=60,
                          env=dict(os.environ, EEMIND_OUTPUT_DIR=str(out)))
    meta = dict(task=task, argv=argv, python=sys.version.split()[0], started=start,
                ended=datetime.now().astimezone().isoformat(), exit_code=proc.returncode)
    (folder / 'command.json').write_bytes(json_bytes(meta))
    for key, raw in [('stdout', proc.stdout), ('stderr', proc.stderr)]:
        public = normalized(raw).replace(str(out).encode(), b'<OUT>').replace(b'\\', b'/')
        (folder / (key + '.txt')).write_bytes(public)
    return proc.returncode


def inventory(folder):
    result = {}
    for p in sorted(folder.rglob('*')):
        if p.is_symlink() or getattr(p, 'is_junction', lambda: False)():
            raise ValueError('不接受链接')
        if p.is_file() and p != folder / 'manifest.json':
            result[p.relative_to(folder).as_posix()] = digest(p.read_bytes())
    return result


def seal(run, target, provenance_data):
    if target.exists() or (run / 'manifest.json').exists():
        raise ValueError('请保留原记录，使用新目录重新测试')
    for task in TASKS:
        if not (run / task / 'command.json').is_file():
            raise ValueError('缺少任务 ' + task)
    answers = json.loads((run / 'answers.json').read_text(encoding='utf-8-sig'))
    if not isinstance(answers, dict) or not all(t in answers for t in TASKS):
        raise ValueError('请完成五项作答')
    files = inventory(run)
    manifest = dict(provenance_data, evidence=files)
    (run / 'manifest.json').write_bytes(json_bytes(manifest))
    with ZipFile(target, 'x', ZIP_DEFLATED) as z:
        for name in [*files, 'manifest.json']:
            z.write(run / name, name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('task', choices=(*TASKS, 'finish'))
    parser.add_argument('mode', nargs='?', choices=('topology', 'solve'))
    parser.add_argument('--system', choices=SYSTEMS)
    parser.add_argument('--constraints', choices=SCOPES)
    a = parser.parse_args()
    data = provenance()
    if a.task == 'finish':
        if any([a.mode, a.system, a.constraints]):
            parser.error('finish 不接受额外参数')
        seal(RUN, HERE / 'evidence.zip', data)
        print('已保存 evidence.zip。未评分，未联网，请人工核实模型身份并检查隐私。')
        return 0
    argv = command(a.mode, a.system, a.constraints)
    code = record(ROOT, RUN, a.task, argv)
    print(' '.join(argv), '\nCLI exit:', code)
    for stream in ('stdout', 'stderr'):
        print((RUN / a.task / (stream + '.txt')).read_text(encoding='utf8'))
    return code


BASE_HASH = 'a41ab3e89916d9687294ca8edac8b231de7d1f8749aebf82b3930f079a4f330e'

if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
