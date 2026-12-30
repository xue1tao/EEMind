# P4 · 保留已锁定接线，求最少改线方案

## 从一次主控改版开始

EEMind-Main-V2 与 Comm 的 J1 第 2 针都是 RX，第 3 针都是 TX。电源与地线保持直通。以下命令以旧线束为起点，输出一份新清单，原工程和输入文件均保持不变。使用 Python 3.12，在仓库根目录运行。

```powershell
python -m eemind solve --system examples/phase2/upgrade.json --constraints examples/phase2/uart-pins.json
```

打开命令打印的 `solution.html`。改动按通信板一侧的物理针号计算。

|主控 J1|通信板 J1 原针号|通信板 J1 新针号|依据|
|---|---|---|---|
|1|1|1|地线锁定|
|2|2|3|RX 接 TX|
|3|3|2|TX 接 RX|
|4|4|4|电源锁定|

若第 2 针也被锁定为同号直通，第二条命令会指出 RX 对 RX 的冲突。第一条命令对已改好的清单再求解，改动应为 0。

```powershell
python -m eemind solve --system examples/phase2/rewired.json --constraints examples/phase2/uart-pins.json
python -m eemind solve --system examples/phase2/upgrade.json --constraints examples/phase2/uart-blocked.json
```

## 约束文件

`left` 和 `right` 是两块板上各一个连接器的针脚列表，使用板卡实例 ID、位号和字符串针号。两边数量相等，每边 1 至 64 个端点。每个选中针脚必须且只能配对一次。`locked` 是必须保留或建立的配对，按左端、右端顺序填写。以下示例只调整两根信号线，其余线束仍参加整图复验。

```json
{
  "left": [["main", "J1", "2"], ["main", "J1", "3"]],
  "right": [["comm", "J1", "2"], ["comm", "J1", "3"]],
  "locked": []
}
```

- 可将系统清单中的 `wires` 设为空数组从零生成。若只填部分旧线，求解器会补齐缺线。范围外的完整导线原样保留。跨越选中范围边界的旧线须先明确归属，程序会拒绝含糊的输入。
- 端子声明必须有效。端子声明和网络名不一致时，请按新版工程更新声明。命名规则提供的候选角色不能代替声明。
- 只处理点对点映射。UART 收发及流控互补，SPI、CAN 和 I²C 同信号相接，电源按单源对负载或地对地，GPIO 按输入对输出。双向 GPIO 的静态方向待确认。多端口总线、供电分支、线长、颜色、壳体防呆与接插件方向均不属于本轮优化目标。

## 优化与复验

每条已有左端导线改接一个不同右端计 1 次。缺少的导线计入新增，新增总数由选中范围确定。算法优先选候选最少的端子，尝试保留已有对端，利用已不可保留的旧线数作为下界，剪去不可能更优的分支。每个进入复验的完整配对都重新构建拓扑并运行 [P3 规则](review.md)。导出前再次检查锁定、覆盖、范围外导线和整图结果。

|退出码|含义|处理|
|---|---|---|
|0|找到唯一最低成本且复验无冲突、无待确认项的方案|生成新清单、接线表和复验报告|
|1|输入格式、路径、采集或文件校验出错|先核对错误信息|
|2|已证明当前约束下无解|查看冲突端子、候选集合或整图否决原因。命令行参数语法错误也沿用 argparse 的 2|
|3|资料不足、同成本多解或搜索达到上限|补充声明、锁定配对或缩小范围|

默认最多访问 20,000 个节点、复验 512 组完整映射。若存在成本不高于最佳方案的待确认候选，同样返回 3。无解和待确认都不导出可直接使用的接线文件。结果只覆盖已声明约束和已实现规则。实际装配前需独立核实额定值、针号视角和电气条件。

## 输出与再次运行

离线目录为 `artifacts/solve-*`。在线采集使用项目根目录的 `.eemind-phase4/run-*`，其中还包括本地 CLI 证据。不要公开包含原始网表和绝对路径的采集日志。

|文件|用途|
|---|---|
|solution.html、solution.json|接线图与变更表，或无法生成方案的原因。JSON 同时记录锁定输入、原始问题和搜索统计|
|before.html、before.json|原始完整拓扑及冲突|
|solved.json|仅替换 wires 后的新系统清单|
|wiring.csv|所选端子的接线表，含旧针号、新针号、角色、动作和锁定状态|
|topology.html、topology.json|改后完整拓扑与复验结果，包括范围外接线|

用 PowerShell 独立检查最近一次离线输出。自定义工程应指定对应的网表快照。

```powershell
$run = Get-ChildItem artifacts -Directory -Filter 'solve-*' |
    Where-Object { Test-Path (Join-Path $_.FullName 'solved.json') } |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
python -m eemind topology --system (Join-Path $run.FullName 'solved.json') --snapshots examples/phase2/boards.json --strict
```

## 复验记录

2026-12-27 在嘉立创专业版 4.1.140.8cc86230 使用上述 upgrade 命令并加 `--from-eda`。Main-V2 两页、Comm 一页，各自原理图 DRC 为 0 条。改前有 UART-01 和 UART-02，改后 4 个跨板组均未见冲突，无待确认。线上与离线八个文件逐字节一致。两个独立会话均关闭。网络来自接口样板，线束和电气角色来自案例声明，未装配实物。

```powershell
python -m unittest discover -s tests
python -m tools.solver_benchmark
```

- 单元测试遍历 UART、CAN、SPI 和 I²C 四芯样例各 24 种排列，96 种均恢复原映射并核对改动数。
- 独立对照脚本在内存中构造四路电源，设六组不同输入窗口和锁定模式。每组的 24 种旧线序都与该组全部 24 种候选排列按电压条件独立计算的结果比对。144 例中唯一最优 87、无解 48、并列最优 9，分类、最少改动数和唯一解映射均符合预期。详见 `artifacts/solver-benchmark.json`，其中索引从 0 开始。这些小规模构造案例无法代表复杂量产线束的求解性能。

## P11.6 无解定位

先核实端点声明，再一次列出角色不兼容的锁定对。把主控改版示例的固定端列表逆序，仍应定位第 2 针的两个 RX。如果冲突出在锁定本身，请核实用途与约束依据，程序不会自动解锁。

进入完整接线搜索前，按角色和锁定范围尝试一一匹配。失败时，从无法匹配的针脚沿候选边和已占用配对回溯，列出一组端点和它们能使用的全部对端。比如两个 TX 只能使用一个 RX，这组端点就无法一一配对。JSON 中的 shortage 只描述该组的缺口，不一定是全工程最大缺口。预检查通过后仍须执行整图电气审查和最少改线搜索。

用 python -m unittest tests.test_solver 检查 512 种三对三候选关系和 64 针争用反例。独立穷举对照仍使用 python -m tools.solver_benchmark。

## P11.8 多个最优配对时核实哪一针

当存在多个同成本最优配对时，工作台和报告指出一个去向不同的固定端，以及两种经过完整审查的示例对端。它们只是帮助核实用途的线索，不能直接用作施工接线。请根据实物或原理图确认后在求解约束中锁定，再次求解。可能需要多次确认。

JSON 的 ambiguity 仅在最优成本得到证明且存在并列时出现。minimum_changes 表示改动已有导线的最少数量，differing_pins 是两个示例之间去向不同的固定端数量。达到搜索上限或关键资料不足时不推断并列。严格模式仍返回 3，不生成接线表或新系统清单。144 个穷举对照中的 9 个并列案例另行核实两个示例均出现在独立计算的最优集合中。
