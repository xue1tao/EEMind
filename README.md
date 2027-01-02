# EEMind · 多板电气审查与智能线束生成平台

[![main 分支 CI](https://github.com/xue1tao/EEMind/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/xue1tao/EEMind/actions/workflows/ci.yml) · [自动化测试与 Windows 候选包复现](docs/release.md)

**换了主控，原来的四芯线束还能用吗？** 两块板各自通过 DRC，插头也能插上，但第 2 针接了两个 RX，第 3 针接了两个 TX。EEMind 把板内网表和板间线束连在一起检查，定位到具体针脚，再按锁定条件寻找改动最少的接法。

#嘉立创EDA AI生态热身赛

[参赛开发分支](https://github.com/xue1tao/EEMind/tree/work/codex-p9) · [目标验收表](ACCEPTANCE.md) · [七例复现](#评委快速复现) · [视频简介](docs/contest.md) · [P13 模型实测与验证包](validation/README.md)

[P14.10 Agent 操作与复核](validation/p1410/README.md)　[离线 CLI、Skill 与八个 MCP 工具](docs/p1410.md)。Codex 20 项本地操作已复算，未联测其他厂商在线 API。

[P14.9 供电结论与验证边界](docs/p149.md)　电压窗口何时可以用于功率折算？用独立算例核对环路直载、多源静态电流和上游故障对增载的影响。

[P14.7 故障隔离与路径预算](docs/p147.md)　输出级还有 320 mA，输入电源却已超载。用三个工况核对局部余量和实际可增载量。P14.7.5 第三轮严格直接 302/336、同因合并 307/336，原始 302/336、308/336 保留。

[P14.6 电源预算与三轮验证](docs/p146.md)　转换效率未知时，已知静态电流仍可证明过载。三轮原始核心盲测分别为 203/204、264/265、334/336。已知题回归分别为 204/204、264/265、334/336。源码与 Windows 便携版的 1,062 个退出码、总体状态及 3,034 份导出一致。第三轮另按工程事实严格判卷为 308/336。

[P14.4 电源域与两轮验证](docs/p144.md)　两轮外部出题的核心盲测分别为 203/204、264/265。P14.4 修复电源域报告后，使用已知答案回归，分别为 204/204、264/265。两套题的核心范围不同，第二轮多板案例少于计划，不能合并或外推为工程准确率。

[P14.2 黑盒验证](docs/p14.md)　外部出题的 282 个黑盒案例中，核心集首轮盲测 203/204（99.51%）。修复直挂 I²C 同址漏判、双电源均流待确认和电流等值误报后，同题回归核心集 204/204，电源树专项由 24/25 提升至 25/25。复测已知答案，不能外推到新工程。

[P13.3 兼容性报告](validation/REPORT.md) 收录 Codex、Antigravity（Gemini Neon）和 Claude Code（操作者确认通过 CC Switch 接入 DeepSeek 的 deepseek-flash）的本地 CLI 操作记录。三份记录各复现 5 项任务、18 个导出文件，均未验证云端 API。

嘉立创 AI 驱动硬件开发工具生态热身赛 · 工具生态赛道。支持嘉立创 EDA 专业版 CLI 只读采集和脱敏网表离线复现，无需模型密钥。

**[完整参赛视频 · 3 分 50 秒 · 中文旁白与字幕](https://raw.githubusercontent.com/xue1tao/EEMind/80750588a50fffc0fa6186fa4f5e44c71d37e4a3/docs/demo/contest.mp4)**　[发布简介与章节](docs/contest.md#视频发布简介) · [字幕](docs/demo/contest.srt)

[![换了主控，旧线束还能用吗？点击下载完整参赛视频](docs/demo/contest-cover.jpg)](https://raw.githubusercontent.com/xue1tao/EEMind/80750588a50fffc0fa6186fa4f5e44c71d37e4a3/docs/demo/contest.mp4)

视频从串口接反讲到最少改线，02:33 起实录单文件复算、解除锁定、撤销和清单误配拦截。若浏览器自动下载，请在本机播放 MP4。解压源码后也可打开 `评审入口.html` 按六个章节观看。

## 评委快速复现

**只改一处锁定，结果会怎样？** 打开解压目录里的 [评审入口](评审入口.html)，在第一段视频下切换第 2 针的锁定状态。下载[可解示例](docs/demo/rewire.json)或[无解示例](docs/demo/blocked.json)，在工作台点「导入工程 → 打开复现文件」，导入后点「求解线束」。前者只交换通信板第 2、3 针，后者指出 RX 与 RX 被锁在一起，不生成接线表。[文件内容和校验范围](docs/phase4.md)

先运行七例验收，在报告顶部依次打开「旧线束」「锁住电源和地」「再锁第 2 针」，再在工作台选择「主控改版」手动改变锁定条件。[电平裕量与负载下限](docs/levels.md)是两个额外的工作台案例，均可逐针查看计算依据。

|拿到的文件|体验工作台|运行七例验收|
|---|---|---|
|完整 Windows x64 评审包|解压后双击「启动工作台.cmd」|双击「一键验收.cmd」，无需另装 Python|
|GitHub 源码 ZIP 或克隆的仓库|Python 3.12 运行 `python -m eemind ui`|运行 `python -X utf8 -m tools.judge --open`|
|单独的 Windows 程序包|双击 EEMind.exe|验收脚本随源码和完整评审包提供|

GitHub 源码不含 Windows 二进制程序。验收报告预期为 **7/7 通过，共核验 31 个导出文件**。通过表示程序给出了预期结果，其中包括识别冲突、无解和资料不足。

|七例验收中的输入|预期结果|单例退出码|
|---|---|---|
|主控改版 `upgrade.json`|第 2 针只有接收端，第 3 针有两个发送端|2|
|共轨供电 `power-budget.json`|总负载 550 mA，供电 500 mA，超出 50 mA|2|
|设备重址 `i2c-addr-conflict.json`|同一总线上两个设备的地址均为 0x48|2|
|缺少地址 `i2c-addr-incomplete.json`|待确认，提示补充地址|3|
|允许改线 `upgrade.json` + `uart-pins.json`|两根线改动，结果与 `rewired.json` 一致|0|
|追加锁定 `upgrade.json` + `uart-blocked.json`|无解，仅保留四份诊断文件|2|
|对比版本 `uart.json` → `upgrade.json`|12 项针脚差异，旧线束受影响 2 根，存在改线方案|2|

输入文件位于 [examples/phase2](examples/phase2)。在仓库根目录运行 `python -X utf8 -m tools.judge` 即可执行全部七例。预期全部命中时，验收脚本返回 0。

[逐项操作和预期结果](docs/judges.md) · [目标验收表](ACCEPTANCE.md) · [开发记录](https://github.com/xue1tao/EEMind/commits/work/codex-p9/)

### 在工作台验证改线建议

打开「主控改版」，保留第 1、4 针锁定，点击「求解线束」。在「逐针改线」里依次点击原接点和建议接点，观察通信板第 2、3 针如何互换。切回原始接线并追加锁定第 2 针，确认报告指出两个 RX 被锁在一起，且本轮没有接线表。

[查看求解和无解依据](docs/phase4.md) · [资料审批与原值保护](docs/p10.md) · [案例复现指南](docs/judges.md)

[早期演示 · P6.4](docs/demo/EEMind.mp4) · [原片字幕](docs/demo/EEMind.srt) · [制作说明](tools/demo/README.md)

完整解压源码或离线评审包后，双击根目录的 `评审入口.html`，可按章节观看视频。GitHub 网页只显示 HTML 源码。

|视频位置|可以复核的结果|
|---|---|
|00:12 导入 → 00:31 版本对比|两条 UART 冲突。针脚表新增 8 针、变更 4 针，旧线束有两根线受影响|
|00:51 求解 → 01:11 追加锁定|第 1、4 针不动，交换通信板第 2、3 针。若再锁住第 2 针则无解，不生成接线表|
|01:34 电平 → 01:54 负载 → 02:09 缺失信息|高电平差 300 mV，电源至少超载 150 mA，传感器地址缺失时保留待确认|
|02:16 验收报告|对照各案例的预期退出码、报告和导出文件|

[观看 P10 工作台实操 · 35 秒，无声中文字幕](docs/demo/pins.mp4) · [字幕](docs/demo/pins.srt)

<details>
<summary>扩展复验、STM32 示例与历史发布包</summary>

**P11.2 旧审批复验**　[资料对照](docs/judges.md#四项资料为何只接受一项)把电流上限从 350 mA 改为 900 mA。运行一键验收，打开「查看过期决定」，核对旧决定全部失效。顶部 CI 徽章对应 main，参赛版本请按开发分支的具体提交复验。

**P10.9 资料核查**　打开一键验收的「查看换算与拦截依据」，检查四项候选中哪些可写入。工作台编辑资料后，旧决定和导出链接自动失效。[四项对照](docs/judges.md#四项资料为何只接受一项)

**P10.5 离线包核对**　将完整评审包解压到新目录，运行「一键验收.cmd」。报告顶部显示提交号与核对的文件数。打开「副本接反对照」，查看目标针脚和实际到达端点。[复验指南](docs/judges.md)

**P10.3 接线复查**　硬件模式会导出移动后的目标映射，分别校验配置副本和目标文件，并用生成时的网表与线束重新核对。[查看示例](docs/p10.md#工作台复查网表和线束)

**P10 工作台副本复查**　生成 .ioc 副本后，点击「校验副本并复查矩阵」即可回读文件。原始输入保留在编辑框中。[操作和范围](docs/p10.md)

**P9.9 共享信号和工程锁定**　[接线核对、异常输入与复验](docs/p99.md)

**P9.7 STM32CubeMX 真实工程**　用 `python -m eemind cubemx --ioc examples/p97 --matrix-only --strict` 复验 ST 官方板级模板。 [工程来源、HAL 对照和副本验证](docs/p97.md)

**P9.6 STM32 引脚重分配**　用 `python -m eemind cubemx --ioc examples/p95/remap-conflict.ioc --repair-mux --strict` 预览最少改动方案。 [锁定、确认和复查](docs/p96.md)

**P9.5 STM32 引脚复用**　用 `python -m eemind cubemx --ioc examples/p95/remap-conflict.ioc --matrix-only --strict` 复现 USART1 重映射冲突。 [支持型号、数据来源和复验步骤](docs/p95.md)

**P9.4 STM32CubeMX**　通过「P8 智能 → CubeMX 映射与复用」导入 .ioc，生成引脚映射并检查接线。命令行、示例与外部兼容性记录见 [CubeMX 使用指南](docs/p94.md)。

**P9.3 固件与网表引脚审查**　打开「P8 智能 → 引脚一致性」，或运行 `python -m eemind pincheck --system examples/p8/p8-normal.json --pinmap examples/p8/pinmap.json --strict`。见[配置说明、三种退出码和机器人对照](docs/p93.md)。

**P9.2 开源机器人复验**　运行 `python -X utf8 -m tools.robot_check`，打开生成的 HTML 查看 [两块 KiCad PCB、原理图与固件的交叉核对](examples/p92/README.md)。完整评审包已将此项集成到一键验收。

**当前开发版**　见 [六板采集记录与竞赛复验](docs/p9.md)。运行 `python -X utf8 -m tools.judge --open` 可复现七个基础案例及扩展检查。以下 v1.0.1 历史发布包不包含新增功能。

**[历史版完整评审包 v1.0.1](https://github.com/xue1tao/EEMind/releases/download/v1.0.1/EEMind-contest-41405e9.zip)**　·　[Windows x64 免安装版](https://github.com/xue1tao/EEMind/releases/download/v1.0.1/EEMind-Windows-x64.zip)　·　[v1.0.1 发布说明及校验值](https://github.com/xue1tao/EEMind/releases/tag/v1.0.1)

复现本分支的新增功能请使用上方参赛开发分支源码，或使用与提交号一致的本地候选包。历史版完整评审包已包含当时的免安装版。使用自定义清单或约束文件的用户建议升级到 v1.0.1。新版会提示 `i2c_devices` 等关键字段的常见拼写错误，并拒绝内容为 `null` 的约束文件。

</details>

## 打开可视化工作台

**v1.0.1 新增[清单编辑器](docs/workbench.md#编辑清单副本)**。选择「地址冲突」→「导入工程」→「载入示例副本」，即可在浏览器里修改设备地址、定位字段误拼、下载清单副本并重新审查。原示例与工程文件保持不变。

**Windows x64 便携包**　完整解压 `EEMind-Windows-x64.zip`，双击 `EEMind.exe`。离线示例无需另装 Python、Node.js 或嘉立创客户端。运行 `.\EEMind.exe check` 可检查资源和报告目录。参见[便携版使用、构建与验证](docs/windows.md)。

**源码**　Windows 用户可双击 [EEMind.cmd](EEMind.cmd)。也可在仓库根目录用 Python 3.12 启动，无需安装第三方运行依赖。下文命令中的 `python -m eemind` 在解压目录中可替换为 `.\EEMind.exe`。

```powershell
python -m eemind ui
```

浏览器会打开「主控改版」示例。点击红色虚线可定位 UART 冲突。保留电源和地线锁定，点击「求解线束」，再切换到「原始接线」对照。导入自己的清单或连接嘉立创客户端前，可先查看[工作台使用指南](docs/workbench.md)。

![主控改版示例中两组 UART 接线冲突](docs/workbench-before.png)

## 第一次接入自己的板卡

**main 分支已提供[工程接入向导](docs/workbench.md#工程接入向导)与 `prepare` 命令，v1.0.1 发布包尚未包含这两项功能。**

在工作台点「接入新工程」，选择「内置样板」中的 EEMind-Main 和 EEMind-Comm，分别勾选 J1。核对两端针号后，点「按同针号添加」→「运行审查」。向导可下载清单和快照。未提供电气声明的信号会保留待确认。

命令行也可以从本机工程、独立 JLCEDA 网表或已有快照提取连接器。用仓库内的两块板离线试跑即可。

```powershell
python -m eemind prepare --project main=EEMind-Main --project comm=EEMind-Comm --snapshots examples/phase2/boards.json
```

预期列出 4 个候选连接器、16 个针脚。在命令打印的目录中查看 `connectors.csv`，按实际接线补充 `system.json`，再与 `boards.json` 一同导入工作台。工具会保留空线束，避免把不同板卡上的同名网络误当成实际接线。详见[工程接入与六板复验](docs/prepare.md)。

## 在拓扑图上编辑电气属性

使用 main 源码打开工作台，选择「电流预算」，点击通信板的 J1 第 4 针。将测试负载从 320 mA 改为 250 mA，预览会按总负载 480 mA 重新审查。点击「保存副本并审查」，可从「导出」取得修改后的系统清单和网表快照。原示例保留 50 mA 的过载结果。

![电气属性编辑器中调整通信板负载并预览整图检查](docs/electrical-power.png)

端子角色需人工确认。电气属性编辑器尚未包含在 v1.0.1 发布包中。详见[可编辑字段、操作与验证边界](docs/workbench.md#电气属性编辑器)。

## 可视化线束设计与装配图

在工作台拓扑栏点击「线束设计」，可直接点击或拖拽左右空闲针脚连线，支持从空线束或未连连接器开始，也可点击导线句柄进行改接、一键互换针脚、删除以及撤销/重做（`Ctrl+Z` / `Ctrl+Y`）。每根导线可记录 IEC 线色、线径、长度与装配备注；连接器顶部支持在「正视 · 插接面」与「背视 · 进线面」之间切换观察方向，切换仅翻转图示排布，物理针号、接线与电气审查结论不变。

![可视化线束设计模式中的背视翻转、线材记录与实时整图预览](docs/harness-design.png)

点「保存副本并审查」将生成独立线束副本，不修改原示例、固定基线或 EDA 工程；点「装配图」或运行 `python -m eemind assembly --system examples/phase2/rewired.json --strict` 可导出可打印的 `assembly.html` 与 `harness.csv`。冲突或资料不足时不会输出误导性通过结论（`--strict` 直接拒绝导出，普通模式与工作台显著标红/标黄警示）。线色、线径与信号名称不作为载流能力或器件额定值依据。详见[可视化线束设计与装配图](docs/workbench.md#可视化线束设计与装配图)。

## 电气检查通过，插接面也能对上吗？

打开 main 工作台，选择「导入工程 → 防误插示例 → 导入并审查 → 逐针对照」。四组电气检查通过，但两个插接面面对面时，A 端 1 号针会对到 B 端 3 号针。清单声明的是 1 号针，程序报告 `FIT-09`。

![虚拟双排连接器的插接面逐针对照](docs/mating-map.png)

在「线束设计」里编辑右侧针位，点击「左右镜像针位 → 应用到草稿」，四个格位都应变为一致。该操作只用于修正示例中故意写反的图纸方向。普通线束不默认比较两端规格。详见[直接对插设置、防误插规则和严格导出](docs/mating.md)。v1.0.1 发布包尚未包含此功能。

## 从 PCB 识别连接器针位

在 main 分支工作台中选「导入工程 → PCB 实采示例 → 导入并审查」。左侧为顶层旋转 90° 的 J1，右侧为底层 J2。两端焊盘间距都是 2.54 mm。打开「线束设计 → 核对针位」可逐针查看原始坐标，按图纸确认插接面后保存副本。示例使用同一测试工程的两个实例，四根导线仅用于演示。

![顶层与底层焊盘候选，均处于待核对状态](docs/pcb-candidates.png)

支持读取板上实际布放的器件和工程库封装。候选布局不会自动覆盖手工针位。[实采数据、复现步骤和使用限制](docs/pcb-layout.md)。v1.0.1 发布包尚未包含此功能。

## 多排连接器与物理针位

打开「导入工程 → 双排缺针示例 → 导入并审查」。左端从插接面观察，右端从进线面观察。找到 8 号针，它在左端第 4 行第 2 列、右端第 4 行第 1 列，线号均为 W07。示例保留待确认提示，适合演示针位与电气结论的区别。

![双排调试口的插接面、进线面及逐行展开接线图](docs/layout-faces.png)

在「线束设计」中按器件图纸配置针位，支持粘贴毫米坐标、移动缺位、旋转与翻面。详见[针位编辑、坐标约定和离线复现](docs/layout.md)。此功能不包含在 v1.0.1 发布包中。

## 从选型计算到工程图、生产文件与验收测试（P7.8–P7.14）

P7.14 将已重算的选型、载流、板位和工艺参数同步到生产审查，编辑线规后保留工程配置。实测表与当前接线及工程参数绑定，切换来源后重新录入。评审可按[三板样例](docs/p7-e2e.md)复现正常流程，再用[整改回归说明](docs/p714.md)验证错误输入受到拦截。

**工作分支已补齐 P7 剩余全部工程能力（尚未包含在 v1.0.1 发布包中）。** 在工作台点击「导入工程 → P7 全流程示例 → 导入并审查」，再点拓扑栏「工程套件」，可基于同一份三板多分支工程依次完成：

- **P7.8 连接器智能选型与 BOM 初稿**（`python -m eemind select`）：基于厂商手册与配套表离线目录推荐配套插头壳体、压接端子与标准线材，区分已核实、候选、资料不足、不兼容与直接对插；同系列/同针距不单独作为配套证明，未经查询不填库存或价格。详见 [docs/selection.md](docs/selection.md)。
- **P7.9 线束载流与压降分析**（`python -m eemind ampacity`）：按 IEC 60228 / ASTM B258 铜阻与显式载流标准表计算单程/回路压降（mV / %）、损耗（mW）及温度/成束降额，不凭线色或线规推定安全电流。详见 [docs/ampacity.md](docs/ampacity.md)。
- **P7.10 线束长度与空间规划**（`python -m eemind route`）：将不同 PCB 局部坐标转换到共同坐标系，结合路径点区分路径长度、预留量、裁线长度与人工确认值；修改板位或路径后重算并联动压降，同时保留人工确认值；缺少安装位置时明确提示。详见 [docs/routing.md](docs/routing.md)。
- **P7.11 专业线束工程图**（`python -m eemind drawing`）：生成可打印分页的多分支尺寸总图（`drawing.html` / `drawing.json`），核对端点、针号、观察方向、端子、剥线长度与加工说明，缺少工艺依据处标为待确认。详见 [docs/drawing.md](docs/drawing.md)。
- **P7.12 线束生产文件包**（`python -m eemind manufacture`）：汇总导出 `procurement_bom.csv`、`cut_list.csv`、`crimp_table.csv`、`wire_labels.csv`、`assembly_sop.html` 与工程图纸并自动回读校验数量与长度；直接对插不裁线，冲突或关键资料不全时严格拦截已确认导出。详见 [docs/manufacturing.md](docs/manufacturing.md)。
- **P7.13 线束测试与验收**（`python -m eemind testplan`）：按预期连接生成通断测试表、错接/短路隔离检查表、空白模板与测试报告，支持正常、断路、短路、错接与未测判定及端点追溯；严格区分构造数据、预期计划与实物实测记录，未测不得判合格。详见 [docs/testing.md](docs/testing.md) 与 [P7 全流程复现指南](docs/p7-e2e.md)。

## 智能分析、可选助手与安全自动修复（P8.1–P8.7）

工作分支已交付 P8 全部核心能力，离线 CLI、工作台与 Windows 免安装版在断网、无模型密钥时均可完整运行。点击「导入工程 → P8 全流程示例 → 导入并审查」，再点击拓扑栏「P8 智能」即可在工作台体验全部六项能力，详细步骤与四份离线案例见 [P8 复现指南](docs/p8.md)：

- **P8.1 智能接口识别**（`python -m eemind recognize`）：结合网络名、器件引脚/芯片信息与跨板接线识别 UART、CAN、SPI、I²C，展示证据链、同名异义拦截、缺线与冲突，绝不自动覆盖已有人工声明。
- **P8.2 器件资料与电气属性**（`python -m eemind datasheet`）：从可追溯结构化摘录提取电压、电流及引脚能力，支持单位换算、推荐工作条件与绝对最大额定值分离、同系列错封装/缺页/矛盾拦截及逐项接受或拒绝。
- **P8.3 跨板电源树**（`python -m eemind powertree`）：跟踪多级来源、变换级（Buck/Boost/LDO）、跨板路径与去重负载，核算跨电压域折算电流/功率、过载、双源、潜在反供、供电环路与缺失效率/容量待核实项。
- **P8.4 智能故障诊断**（`python -m eemind diagnose`）：实时重算并关联多源规则命中至板/口/针/网/线号与受影响路径，去重分级（P0/P1/P2）并分列已知事实、可能原因（无充分证据不断言唯一原因）、建议与验证方法。
- **P8.5 可选多模型助手**（`python -m eemind ask`）：提供可替换的离线规则与 OpenAI/Anthropic/Gemini 兼容适配接口，默认关闭且严格只读；断网、无密钥、超时或格式异常时自动离线回退，外部文本仅作数据，严禁模型执行命令、改工程或批准放行。
- **P8.6 工程自动修复**（`python -m eemind repair`）：在独立副本上完成建议、变更预览、差异清单、确认、原子应用、复查与撤销，保留锁定、人工声明、针位与未受影响参数，显式拦截取消、过期预览、锁定冲突、无解、新风险与重复应用，并自动标记旧实测记录失效。
- **P8.7 工程可靠性** 对照快照核对手册中的器件和端点，检查电压条件、功率与电流上限，将显式电源树和资料异常纳入生产放行。工作台重算后，助手、诊断和修复副本使用同一组参数。见 [故障复现与验收](docs/p8.md#p87-工程可靠性整改)。

## 判断旧线束能否沿用

在「主控改版」示例中点击「版本对比」，以「原版主控」为基线。分别查看旧板原接线、新板沿用旧线束、新板当前接线。工作台支持固定自己的快照作为基线，并可导出变更报告、差异表和通过复验的建议清单。

```powershell
python -m eemind compare --baseline examples/phase2/uart.json --system examples/phase2/upgrade.json --strict
```

预期识别 4 个针脚变更、8 个新增针脚和 2 根受影响的原导线。当前清单存在两个 UART 冲突，命令返回 2。查看[版本对比、锁定与变更报告](docs/compare.md)。

## 用命令行复现主控改版

原版与改版主控的 UART 针序相反。使用相同的四芯线束，再交换通信板一端的 2、3 号针脚，对比三份报告。

```powershell
python -m eemind topology --system examples/phase2/uart.json
python -m eemind topology --system examples/phase2/upgrade.json
python -m eemind topology --system examples/phase2/rewired.json
```

预期冲突组数依次为 **0、2、0**。网表来自真实 EDA 接口样板，线束和电气声明来自案例输入。查看[检查范围、端子声明与退出码](docs/review.md)。

## 自动生成最少改线方案

锁定 J1 的地线和供电端，求解器会重新分配另外两根信号线，保留原工程。以下命令预期交换通信板 J1 的第 2、3 针，输出 2 条改动和 0 条新增。

```powershell
python -m eemind solve --system examples/phase2/upgrade.json --constraints examples/phase2/uart-pins.json
```

打开终端打印的 `solution.html` 查看逐针改线图、CSV 接线表和改前改后审查。把约束文件换成 `uart-blocked.json` 可复现无解。详见[范围、锁定、复验与独立穷举对照](docs/phase4.md)。

## 跨板电气审查

已支持 UART、CAN、I²C、SPI、GPIO 和电源的限定规则。运行以下命令，先查看三板共用同一供电轨时的预算缺口，再复现固定案例。第一条命令预期返回 2，报告指出缺口为 50 mA。

```powershell
python -m eemind topology --system examples/phase2/power-budget.json --strict
python -m tools.benchmark
```

详见[四组嘉立创在线复验、输入字段及 127 个构造案例](docs/phase3.md)。报告里的负载、角色与器件地址来自人工输入，尚未做实物验证。

## 五板拓扑与测试

在仓库根目录用 Python 3.12 执行以下命令。离线回放使用五个真实工程的脱敏网表子集。无需安装依赖或连接大模型。

```powershell
python -m eemind topology
python -m unittest discover -s tests -v
```

在终端打印的目录中打开 `topology.html`，点击组号可以追踪针脚。机器可读结果保存在同目录 `topology.json`。默认示例应得到 5 块板、40 个针脚、20 个独立板内网络、4 根显式导线和 16 个连通组。默认五板清单故意不提供端子声明，4 个跨板组均应为待确认。

已有五个本地工程时可运行 `python -m eemind topology --from-eda`。如需换用自己的工程清单、复现测试或创建样板，见[多板接入说明](docs/phase2.md)。

## 第一阶段兼容命令

在仓库根目录使用 Python 3.12，无第三方依赖。前两条命令无需安装嘉立创客户端。

```powershell
python -m eemind replay
python -m unittest discover -s tests -v
python -m eemind live
```

replay 读取仓库内的脱敏网表，预期为 8 个针脚、4 个网络。第一阶段的 15 项测试已纳入当前测试集。

live 需要 Windows、已启动的嘉立创专业版和本地 [EEMind-Main 样板](examples/phase1/README.md)。在启动前保存并关闭该样板窗口。默认从用户文档目录 LCEDA-Pro/config.json 确认工程根目录，配置位置不同时可追加 `--config "D:/LCEDA-Pro/config.json"`。验证成功后打印报告路径，保留原始响应于工程根目录的 .eemind-phase1/run-* 子目录。失败时检查本轮返回值，勿把历史报告当成最新结果。

## 阶段进度

[第一阶段实测](docs/phase1.md) 与 [接口和架构决策](docs/architecture.md)。当前版本已验证五板联合建模与第六份双图页改版样板，支持指定范围的点对点线束求解。

从最初的单板逐针核对，到多板审查、线束求解、改版对比和便携包验证，各阶段的实测结果与限制见[验收表](ACCEPTANCE.md)。

## 工程规划

主控板 EEMind-Main，电源板 EEMind-Power，电机接口板 EEMind-Motor，传感器板 EEMind-Sensor，通信板 EEMind-Comm，版本对照板 EEMind-Main-V2。名称代表计划范围，实际进度以验收表为准。

## 设计约束

- 通过 [嘉立创官方 CLI](https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md) 访问工程，仅关闭本次创建的会话。
- 板内网络以工程实例隔离。同名网络不会自动跨板合并。
- 供电能力、电平、接口角色和配接方向须有依据。缺失时标记待确认。
- 真实输入、人工预期、运行输出分别保存，不将日志中的本机路径和用户信息上传。
