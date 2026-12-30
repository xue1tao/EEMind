"""Build separate, reproducible runner and reviewer ZIPs from the pinned inputs."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
if __package__:
    from . import agent
else:
    import agent


def build(dest):
    dest.mkdir(exist_ok=True, parents=True)
    common = {name: agent.ROOT / name for name in agent.provenance()['files']}
    common['agent.py'] = agent.HERE / 'agent.py'
    kits = {
        'EEMind-P13': {'PROMPT.md': agent.HERE / 'PROMPT.md',
                       'answer-template.json': agent.HERE / 'answer-template.json'},
        'P13-review': {'verify.py': agent.HERE / 'verify.py',
                       'examples/phase2/rewired.json': agent.ROOT / 'examples/phase2/rewired.json',
                       'tools/judge.py': agent.ROOT / 'tools/judge.py',
                       '复核说明.md': agent.HERE / 'REVIEW.md'},
    }
    for kit, extra in kits.items():
        destfile = dest / (kit + '.zip')
        with ZipFile(destfile, 'w') as archive:
            for name, src in sorted({**common, **extra}.items()):
                info = ZipInfo(kit + '/' + name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, agent.normalized(src.read_bytes()), ZIP_DEFLATED)
        print(destfile.name, agent.digest(destfile.read_bytes()))


if __name__ == '__main__':
    build(Path(__file__).resolve().parent)
