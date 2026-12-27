# 多板接入与复现

## 这批样板验证了什么

五个独立 .eprj3 工程均使用两只 C124378 四针排针，J1 镜像，J2 默认方向。板内两只排针同号相连。样板用来验证网表和线束的建模能力，尚未包含完整的电源、控制器、驱动器或可投板布局。

|实例|工程|板内 1、2、3、4 针|
|---|---|---|
|main|EEMind-Main|GND，UART_TX，UART_RX，VCC_3V3|
|comm|EEMind-Comm|GND，UART_RX，UART_TX，VCC_3V3|
|sensor|EEMind-Sensor|GND，I2C_SDA，I2C_SCL，VCC_3V3|
|motor|EEMind-Motor|GND，CAN_H，CAN_L，VCC_5V|
|power|EEMind-Power|GND，VCC_12V，VCC_5V，VCC_3V3|

样板均用嘉立创专业版 4.1.140.8cc86230 实际建立并重开。2026-12-26 两轮采集的原理图 DRC 均为 0 条。第二轮直接采集与首轮脱敏后回放的 topology.json 逐字节相同。匹配仅证明当前样板的解析可复现。

## 输入约定

从 v1.0.1 起，程序在读取网表前检查系统清单保留字段和每块板的 `connectors`。例如把 `i2c_devices` 写成 `i2c_deivces` 或把 `connectors` 写成 `connector` 会报错，并给出建议字段名。支持识别单复数、大小写、空白、下划线、连字符和相邻字符互换。其他自定义元数据仍可保留，请勿依赖程序识别任意拼写错误。

[system.json](../examples/phase2/system.json) 记录板卡实例和物理线束。[boards.json](../examples/phase2/boards.json) 来自五个基础工程及 Main-V2 的 JLCEDA 2.0.0 实测网表，仅保留工程名、原理图、页名、DRC、位号、封装、物料与针脚映射。原始日志留在本地。

- boards 中 id 是唯一实例标识，同一 project 可以重复使用。板内网络用实例、原理图和网络名共同标识。空网络名保持待确认，不会按空值合并。
- 省略 connectors 时按位号或封装前缀列出连接器候选。该方法有误判可能。可用 `"connectors": ["J1", "CN2"]` 明确指定范围，跳过自动选择。
- wires 中每条线是一对端点，每端使用三个字符串，如 `[["main","J1","2"],["comm","J1","2"]]`。当前仅支持跨板点对点线束，重复占用物理端子会报错。网络推断只依赖网表与清单，程序没有测量实际装配。
- 生成的 groups 是按导通关系合并后的分组。只追踪被选连接器上的端子。最终检查仍需核实引脚方向、电平、配接视角等条件。

## 三个可复现案例

在仓库根目录执行。每次运行都新建独立报告目录。

|用例|命令|预期结果|
|---|---|---|
|五板与四根线|python -m eemind topology|20 个板内网络合为 16 组。main/J1/2 的 TX 与 comm/J1/2 的 RX 在同组|
|同名网络隔离|python -m unittest discover -s tests -k independent_boards|移除所有线束后 20 组，各板 GND 独立|
|错误针号|python -m unittest discover -s tests -k missing_pin|将第 1 针改成 99，程序拒绝未知端子，测试通过|

自定义输入可用 `python -m eemind topology --system my-system.json --snapshots my-boards.json`。未提供快照路径时使用清单旁的 boards.json。

## 本机 EDA 采集

1. 在 Windows 上启动嘉立创专业版。确保 doctor 连接且版本匹配。保存并关闭目标工程窗口。已有打开的同名工程时，工具拒绝接管。
2. 如果五个样板均不存在，可运行 `python -m tools.seed Main Comm Sensor Motor Power`。此命令会创建真实本地工程，需能访问器件库。已有 Main 时只列其余名称。遇到同名目录将停止，不覆盖或删除。中途失败可能留下部分工程，先检查日志及目录。Main 的首次建图是在第一阶段手动编排 CLI 完成，批量建图脚本在本机验证了 Sensor、Motor、Power，Comm 在恢复首次建图后单独完成填充。
3. 运行 `python -m eemind topology --from-eda`。自定义工程可追加 `--system my-system.json`，工程应位于配置根目录的“工程名/工程名.eprj3”，显示名与工程名相同。默认配置为用户文档下 LCEDA-Pro/config.json，可用 --config 指定。
4. 工具按工程串行打开半离线隐藏会话，等待数据就绪，读取一张原理图下的所有图页，检查工程身份与 DRC，再关闭自建会话。结果置于首个工程根目录的 .eemind-phase2/run-*。有 DRC 条目时仍保留拓扑并显示条数，请检查对应 invoke 日志。

新增改版样板可单独运行 `python -m tools.seed Main-V2` 创建。已验证同一原理图下的 P1 与 P2 两页。多页快照须提供 pageRefs，以图页名为键、位号列表为值。重复位号、缺页和图页与总网表位号集合不符均中止导入。多原理图工程、多单元共用位号及刻意排除网表的器件尚不支持。实际采集日志包含本机信息，请勿上传。
