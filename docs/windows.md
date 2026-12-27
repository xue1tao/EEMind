# Windows x64 便携版

## 从压缩包运行

面向 Windows 10/11 x64，启动器使用 .NET Framework 4.5 或更高版本，界面使用本机浏览器。程序未做代码签名。仓库保存构建工具，ZIP 和校验文件在本机构建生成。只运行来源可信的程序包，校验和用于发现传输损坏。

1. 将 `EEMind-Windows-x64.zip` 与对应的 `.zip.sha256` 放在一起。在该目录打开 PowerShell，执行以下命令核对摘要。
2. 完整解压 ZIP，保留 `runtime`、`eemind`、`examples`。进入解压目录，双击 `EEMind.exe`。工作台仅监听本机回环地址。浏览器未自动打开时，复制终端里的地址。
3. 保留第 1、4 针的锁定，点击「求解线束」。通信板 J1 的第 2、3 针应互换。按[工作台指南](workbench.md)尝试额外锁定、文件导入与版本对比。
4. 导出所需文件。采集完成后回到控制台按 Ctrl+C。关闭浏览器标签页不会退出服务。

```powershell
$zip = 'EEMind-Windows-x64.zip'
$expected = ((Get-Content "$zip.sha256" -Raw) -split '\s+')[0]
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $expected) { throw '压缩包校验失败' }
```

## 从解压目录复现

以下命令使用包内示例，无需网络、密钥或编辑器。每次运行后用 `$LASTEXITCODE` 查看退出码。

```powershell
.\EEMind.exe check
.\EEMind.exe replay
.\EEMind.exe topology --system examples/phase2/upgrade.json --strict
.\EEMind.exe solve --system examples/phase2/upgrade.json --constraints examples/phase2/uart-pins.json
.\EEMind.exe solve --system examples/phase2/upgrade.json --constraints examples/phase2/uart-blocked.json
.\EEMind.exe compare --baseline examples/phase2/uart.json --system examples/phase2/upgrade.json --strict
```

|命令|预期退出码|核对点|
|---|---|---|
|check|0|识别 16 个示例，检查网页、采集脚本、样例 JSON 和报告目录读写。只探测 CLI 与配置文件是否存在|
|replay|0|显示样板针脚和 `replay OK`|
|topology|2|两组 UART 冲突，生成 topology.html 和 topology.json|
|solve 可解|0|8 个导出文件，solved.json 的导线与 rewired.json 一致|
|solve 无解|2|说明锁定冲突，本次目录无 wiring.csv 与 solved.json|
|compare|2|4 个针脚变更、8 个新增、2 根旧线受影响。建议可解，输入仍有冲突|

离线输出默认保存到 `%LOCALAPPDATA%\EEMind\artifacts`。可在启动前设置 `$env:EEMIND_OUTPUT_DIR = 'D:\我的报告'`。相对输入路径按调用时的工作目录解释。端口占用时执行 `.\EEMind.exe ui --no-browser` 让系统分配端口。自检缺少资源时请重新完整解压，报告目录无写权限时请改用可写目录。

真实工程采集需要嘉立创 EDA 专业版、可用的 CLI 和配置文件、匹配的本地工程与接口声明。先按[官方指南](https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md)验证 `lceda-pro doctor`、目标目录及工程，再参照[版本对比说明](compare.md)进行只读采集。真实工程对比在工程根目录的 `.eemind-phase5/run-*` 中保存证据，含本地路径和网表，请勿公开原始日志。

## 开发者构建与复验

推荐用[候选包构建与验收](release.md)一次完成打包和解压复验。以下是分步操作，适用于单独排查构建或验证问题。

在 Windows x64 上准备 Git、Python 3.12 和 .NET Framework 自带的 Framework64/v4.0.30319/csc.exe。从仓库根目录执行。首次构建下载 [CPython 3.14.11 官方 Windows x64 嵌入包](https://www.python.org/downloads/release/python-31411/)。离线构建可先放置 `build/python-3.14.11-embed-amd64.zip`。下载与缓存均需通过内置的官方 SHA-256 校验，校验不符时停止。

```powershell
python -X utf8 -m unittest discover -s tests
python -X utf8 -m tools.benchmark
python -X utf8 -m tools.solver_benchmark
python -X utf8 -m tools.build_windows --out dist/P6.3
python -X utf8 -m tools.verify_windows dist/P6.3/EEMind-Windows-x64.zip
python -X utf8 -m tools.contest_bundle
```

输出目录已有同名 ZIP 或校验文件时请另选新目录。构建器按 Git 跟踪清单复制当前工作树中的应用代码、网页与示例，交付前须核对工作区。只改动运行时的 `python314._pth` 以加入应用目录，保留 `runtime/LICENSE.txt`。启动器禁写字节码。构建步骤可重复，编译时间和 ZIP 元数据可能使不同批次摘要不同。

### P5.3 本机验证记录

- 构建代码提交 `612d330`。本次 ZIP 为 12,473,725 字节，SHA-256 为 `0b2b276a18d6d3e3055b5772b484cc651392fff9240062962fe43d47ae13b1b5`。
- 172 项源码测试通过。127 个固定审查案例、144 个独立求解对照案例均无预期偏差。
- 验证脚本重新解压到带中文和空格的临时目录，从其他目录启动，PATH 仅保留 System32，并设置干扰性的 Python 环境和同名模块。上述六组命令及缺失输入、资料不足、端口占用均符合预期。运行前后安装目录文件清单与修改时间一致。
- 用解压版启动 `.\EEMind.exe ui --port 8863 --no-browser`。在具备 Playwright 与 Chromium 的源码环境运行 `node tools/ui_smoke.cjs http://127.0.0.1:8863/`，验证 14 个示例、导入、锁定、求解、8 项导出、固定基线、版本对比和窄屏布局。Ctrl+C 后确认端口关闭。
- 便携版只读采集 Main、Comm、Main-V2 三个样板。16 份 CLI JSON 的 ok 均为 true，3 个本次会话关闭，保留原有会话。11 项导出与 P5.2 源码版同一案例逐文件摘要一致。
- 本轮在开发机上隔离路径验证，未覆盖全新 Windows 虚拟机、强制只读目录或所有浏览器。电气结论仅适用于给定样板、规则与约束，未经实物验证。
