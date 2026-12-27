# 第三阶段 · 跨板电气审查

## 复现一次故障

在仓库根目录用 Python 3.12 运行，无需额外依赖。样例复用第二阶段的网表快照。若系统使用其他目录，传入同目录的 boards.json 或加 `--snapshots` 指定快照。

```powershell
python -m eemind topology --system examples/phase2/spi-swap.json --strict
python -m eemind topology --system examples/phase2/spi.json --strict
python -m tools.benchmark
python -m unittest discover -s tests
```

第一条命令应指出 J3 第 1、2 针互换，返回 2。第二条返回 0。打开终端输出的 topology.html，点击组号追踪针脚，在同目录的 topology.json 查看原始声明与规则编号。严格模式优先级见[规则表](review.md)。

## 2026-12-27 在线与离线对照

使用嘉立创专业版 4.1.140.8cc86230，只读采集接口样板。下列清单位于 examples/phase2。用相同的清单分别运行离线命令和加 `--from-eda` 的在线命令。各示例的 JSON、HTML 在本轮环境下逐字节一致，采集涉及的样板原理图 DRC 均为 0 条。客户端返回的网表提供针号、网络和位号。设备、线束、电阻、方向和电流均由清单模拟，未测量实物。

|清单|输入|预期结果|严格模式|
|---|---|---|---|
|i2c-addr-conflict.json|Sensor 两实例，同一总线两台目标设备均为 0x48|I2C-03 一项|2|
|spi-swap.json|Main-V2 两实例，P2 页 J3 交换数据线|SPI-01 两组|2|
|power-budget.json|Main 的同一电源轨经 J1 与 J2 分别接 Comm 与 Sensor|PWR-08 合计 550 mA，超过 500 mA 预算 50 mA|2|
|can.json|Motor 两实例，H、L 各自直连，两端各声明 120 Ω|CAN-04 标称并联 60 Ω|0|

## 端子声明约定

- **电源**。SOURCE 的 `max_current_ma` 是该板该网络的可供电流，使用正整数 mA。SINK 的 `load_ma` 是该板该网络的总负载，使用非负整数 mA。相同板内网络的多个引出端填写相同参数，按板卡实例与板内网络合并后计一次。单源且同组已接线端子声明有效、限额与各受电端负载齐全时核算完整预算（PWR-08 / PWR-09）。单源、限额明确且同组全部已接线端子身份与供电关系有效无矛盾时，即使部分受电端缺少 `load_ma`，仍保留资料缺项（PWR-07）；若已知负载之和已超出可供电流，则同时以 PWR-08 报出已知负载至少超出的差额，不假定未知负载为零或总额已确定；若已知负载之和低于或等于限额，则仅保留 PWR-07 待确认，不给出 PWR-09 余量。多源、缺少可供电流或同组存在缺失、过期、冲突、矛盾声明时不作超限下限判断。全部省略电流字段时保留原有电压检查。未建模浪涌、导线压降、支路限流和不同电源轨共享上游限额。
- **SPI**。按每个连接器一个四线端口处理。为 MOSI、MISO、SCK、CS 各填 `spi_role`，取值为 `controller` 或 `peripheral`。共享 MISO、共享片选、多个控制端或端口不完整均需要复核。未建模三线、级联、时序和片选有效电平。参见 [ADI SPI 接口说明](https://www.analog.com/en/resources/analog-dialogue/articles/introduction-to-spi-interface.html)。
- **GPIO**。IN、OUT、BIDIR 分别表示输入、固定输出、双向。只对 OUT 填 `drive`，取值为 `push_pull` 或 `open_drain`。同组多个固定输出且存在推挽驱动时报告争用风险。仅开漏、双向、只有输入或缺少驱动方式均需核实。方向切换、三态、上电默认电平和电流限制需另查。参见 [TI 驱动争用说明，第 2 节](https://www.ti.com/lit/an/sbaa565/sbaa565.pdf)。
- **CAN**。默认核对 H/L 极性。在 CAN_H 填 `can_termination_ohm` 可选择双端直连检查，填标称正整数 Ω 或 `null` 表示明确未装。必须有唯一对应的 CAN_L 组。该模式按每端 120 Ω 的样例设计目标比较，非通用容差规则。多节点、分裂终端、电缆特性和终端实际位置需独立核验。参见 [TI 收发器应用说明](https://www.ti.com/lit/ds/symlink/sn65hvd1040a-q1.pdf)。
- **I²C**。详见[设备地址和可选上拉参数](i2c.md)。未声明设备时只核对已有线序和可选上拉。

## 固定回归集

`python -m tools.benchmark` 重新生成并回读 artifacts/benchmark.json，任一结果与预期不一致时返回非零。每条记录包含人工预期、实际分类、命中的规则，以及线序案例中预期和实际的错误端点。

|来源|冲突|未见冲突|待确认|
|---|---:|---:|---:|
|UART、CAN、I²C、SPI 各 24 种四芯排列|92|4|0|
|常规 7 位地址相同及不同|6|6|0|
|电流预算、电压范围、改版纠正和资料不足|4|5|2|
|内存中构造的 GPIO 网络|3|2|3|
|合计|105|17|5|

本轮漏报 0/105，误报 0/17，待确认正确 5/5。92 种错序全部核对了左端出错针脚集合。待确认不计入正常对照，正常案例被误判成待确认同样会使回归失败。线序排列共享基础样板，样本并非独立抽样，不能据此推算客户工程的准确率。电阻边界和多端口场景另有单元测试，未计入上述案例。
