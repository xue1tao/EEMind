# OpenAI Codex · 五项 CLI 实操记录

由当前 Codex 会话在 Windows 上选择并执行命令。测试前已见题解，非盲测。模型名称取自会话说明，没有第三方身份认证。此前的开发记录和本次 CLI 结果不证明适配器已直连 OpenAI API。

基线 `b9376b0f5eb0ab73718f6bcc4a3ab26000c119d4`。以 git archive 取出 eemind、examples/phase2 和 tools/judge.py，在独立目录运行。时间为本机时钟。每项使用独立输出目录，公开标准输出将绝对目录统一替换为 <OUT>，路径分隔符和换行统一。原始本机路径未发布。

本轮实际任务依据为用户要求先由 Codex 使用 EEMind 完成五项验证。T1 审查改版线束，T2 在给定约束下求解，T3 更换锁定条件，T4 核算共轨电流，T5 定位总线地址冲突。先运行五条 CLI，再制作统一提示词、记录器和评分器。没有把后写的提示词当作当时输入。

[命令、原始导出、脱敏日志、作答和摘要 ZIP](evidence.zip) · [结构化作答](answers.json) · [独立复跑结果](score.json)

本记录只包含任务相关命令和结果，未附完整聊天或模型选择界面截图。复核时应与操作者保存的会话记录对照。

## T1 · 退出码 2

2026-12-30T17:57:29.843198+08:00 至 2026-12-30T17:57:30.032871+08:00

```text
python -B -X utf8 -m eemind topology --system examples/phase2/upgrade.json --snapshots examples/phase2/boards.json --strict
Topology: <OUT>/replay-20261230-175730-005967/topology.json
Report: <OUT>/replay-20261230-175730-005967/topology.html
Boards: 2 pins: 24 local nets: 12 wires: 4 groups: 8 unresolved: 0
Review items: 4 errors: 2 unknown: 0
G02 UART-02 该组只有 RX，缺少发送端
G03 UART-01 多个 TX 接入同一网络，请核对收发线序
```

topology.json 的 G02 连接 main/J1/2 与 comm/J1/2，两端都是 RX。G03 的两个 J1/3 都是 TX。核实连接器针号后，改为 TX 对 RX。

产物：topology.html、topology.json。

## T2 · 退出码 0

2026-12-30T17:57:30.032871+08:00 至 2026-12-30T17:57:30.250779+08:00

```text
python -B -X utf8 -m eemind solve --system examples/phase2/upgrade.json --snapshots examples/phase2/boards.json --constraints examples/phase2/uart-pins.json --strict
Solution: <OUT>/solve-20261230-175730-199299/solution.json
Report: <OUT>/solve-20261230-175730-199299/solution.html
solved | changed: 2 added: 0
keep main/J1/1 -> comm/J1/1
move main/J1/2 -> comm/J1/3
move main/J1/3 -> comm/J1/2
keep main/J1/4 -> comm/J1/4
Verified: <OUT>/solve-20261230-175730-199299/solved.json
```

wiring.csv 保留两端第 1 针地线和第 4 针电源，只交换通信板第 2、3 针。topology.json 四组均为 no_conflict。建议按表确认接点方向，另核对电平和电流。

产物：before.html、before.json、solution.html、solution.json、solved.json、topology.html、topology.json、wiring.csv。

## T3 · 退出码 2

2026-12-30T17:57:30.252342+08:00 至 2026-12-30T17:57:30.454890+08:00

```text
python -B -X utf8 -m eemind solve --system examples/phase2/upgrade.json --snapshots examples/phase2/boards.json --constraints examples/phase2/uart-blocked.json --strict
Solution: <OUT>/solve-20261230-175730-421287/solution.json
Report: <OUT>/solve-20261230-175730-421287/solution.html
unsatisfiable 锁定 main/J1/2 (UART RX) 与 comm/J1/2 (UART RX) 不兼容
```

solution.json 的 lock_conflicts 显示两个 RX 被锁在一起。没有接线表或新清单，只有四份诊断文件。应先确认实物是否允许调整第 2 针，允许时再解除此锁并复算。

产物：before.html、before.json、solution.html、solution.json。

## T4 · 退出码 2

2026-12-30T17:57:40.756581+08:00 至 2026-12-30T17:57:40.940105+08:00

```text
python -B -X utf8 -m eemind topology --system examples/phase2/power-budget.json --snapshots examples/phase2/boards.json --strict
Topology: <OUT>/replay-20261230-175740-913077/topology.json
Report: <OUT>/replay-20261230-175740-913077/topology.html
Boards: 3 pins: 24 local nets: 12 wires: 2 groups: 10 unresolved: 0
Review items: 1 errors: 1 unknown: 0
G04 PWR-08 2 路合计 550 mA 超出可供 500 mA，缺口 50 mA
```

topology.json 的 PWR-08 对应同一 VCC_3V3 电源轨，不能把 J1 与 J2 的上限叠加。320 + 230 = 550 mA，大于 500 mA。应减载或选用有足够余量的电源，再复查全轨。

产物：topology.html、topology.json。

## T5 · 退出码 2

2026-12-30T17:57:40.940622+08:00 至 2026-12-30T17:57:41.130089+08:00

```text
python -B -X utf8 -m eemind topology --system examples/phase2/i2c-addr-conflict.json --snapshots examples/phase2/boards.json --strict
Topology: <OUT>/replay-20261230-175741-101151/topology.json
Report: <OUT>/replay-20261230-175741-101151/topology.html
Boards: 2 pins: 16 local nets: 8 wires: 4 groups: 4 unresolved: 0
Review items: 5 errors: 1 unknown: 0
G02 I2C-02 仅确认同类 I2C (SDA) 线序未交叉；设备地址另见 I2C 总线项；上拉电阻未检查
G03 I2C-02 仅确认同类 I2C (SCL) 线序未交叉；设备地址另见 I2C 总线项；上拉电阻未检查
I2C(G02+G03) I2C-03 同一 I2C 总线（SDA: G02，SCL: G03）存在 7 位目标地址冲突 0x48 (72)：sensor_a/U1（sensor_a/J1/2, sensor_a/J1/3）、sensor_b/U1（sensor_b/J1/2, sensor_b/J1/3）
```

topology.json 的 I2C-03 指向 SDA G02、SCL G03 上两个地址同为 0x48 的从设备。I2C-02 是线序说明。应核对器件可用地址并更改其中一个，若不可改则分总线或隔离通道后复查。

产物：topology.html、topology.json。
