"""Offline checks. Never launch the editor or open an EDA project."""
import sys
import tempfile

from .bridge import find_cli
from .contracts import read_json
from .paths import output_root
from .ui import ASSETS
from .workbench import CASES


def check(root, config):
    print("Python", sys.version.split()[0])
    files = [root / "eemind/web" / name for name, _ in ASSETS.values()]
    files.extend(root / "eemind" / name for name in ("read_board.js", "read_main.js"))
    examples = root / "examples"
    files.extend(examples / "phase1" / name for name in ("netlist.json", "expected.json"))
    cases = [name for name, *_ in CASES] + ["boards", "uart-pins", "uart-blocked"]
    files.extend(examples / "phase2" / (name + ".json") for name in cases)
    files.extend(examples / "p8" / (name + ".json")
                 for name in ("p8-boards", "p8-normal", "p8-conflict", "p8-incomplete", "p8-e2e-workbench"))
    folder = output_root().resolve()
    print("报告目录", folder)
    try:
        for path in files:
            if not path.is_file() or not path.stat().st_size:
                raise OSError(f"缺少资源或文件为空 {path}")
            if path.suffix == ".json":
                read_json(path)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder) as probe:
            probe.write(b"EEMind")
            probe.seek(0)
            if probe.read() != b"EEMind":
                raise OSError("报告目录读写验证失败")
    except (OSError, ValueError) as exc:
        print("离线检查失败", exc)
        return 1
    print(f"离线资源和目录读写正常，共 {len(CASES)} 个示例")
    if config is not None and find_cli() and config.is_file():
        print("检测到嘉立创 CLI 和配置文件，端点状态需另用 lceda-pro doctor 确认")
    else:
        print("未找到嘉立创 CLI 或配置文件，可使用离线模式")
    return 0
