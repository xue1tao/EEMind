# EEMind 评审复现指南

**工具生态赛道 · 机器人多板联调**

机器人换了一版主控，旧线束的连接器仍能插上。两端的第 2 针现在都是接收端，第 3 针都是发送端。单板内部的连接没有交代两块板如何配接，工程师需要在上电前确认旧线束能否复用，以及哪些线可以改。

EEMind 把嘉立创 EDA 专业版的工程网表、接口声明、线束配对分开建模。按板卡实例、位号和针号定位端子，在给定连接器范围和锁定条件下求改动最少的配对，回到整张连接图复验。只有验证通过的方案才导出接线表。

## 用浏览器复现主案例

下载并解压仓库源码，在含 README.md 的根目录用 Python 3.12 运行 `python -X utf8 -m eemind ui`，无需第三方库、网络或模型密钥。有[便携包](windows.md)时可直接双击解压后的 EEMind.exe。

1. 点击「导入工程」，分别选择 [upgrade.json](../examples/phase2/upgrade.json) 和 [boards.json](../examples/phase2/boards.json)，留空可选约束。确认有两条红色导线，点击审查结果定位冲突。
2. 也可以直接选择「主控改版」。点击「版本对比」，以「原版主控」为基线，点击「开始对比」。检查旧线束影响与针脚差异。返回原图。
3. 保留电源和地线锁定，点击「求解线束」。查看改线后的第 2、3 针，在「导出」里打开逐针接线表。
4. 切换到「原始接线」，额外锁住第 2 针，再求解。查看无解原因，确认本轮没有接线表。结束时在终端按 Ctrl+C。

## 一条命令复验七例

**完整评审包**　解压到本机，双击「一键验收.cmd」。随包运行时会调用同目录下的 EEMind-Windows-x64/EEMind.exe。无需安装 Python 或编辑器。结果默认写入 `%LOCALAPPDATA%\EEMind\artifacts\judge-时间戳\`。可用环境变量 EEMIND_OUTPUT_DIR 指定其他可写目录。终端显示本轮报告路径。自动化场景可执行 `.\一键验收.cmd --no-browser`，不弹浏览器、不暂停。

**源码**　在仓库根目录用 Python 3.12 运行以下命令。结果默认写入 `artifacts/judge-时间戳/`。追加 `--open` 可在测试结束时打开报告。

```powershell
python -X utf8 -m tools.judge
```

|案例|输入文件，均位于 [examples/phase2](../examples/phase2)|单项退出码|可核对结果|
|---|---|---|---|
|旧线束冲突|upgrade.json|2|UART-02 缺少发送端，UART-01 多个发送端|
|共轨电流预算|power-budget.json|2|PWR-08，550 mA 超过 500 mA，缺口 50 mA|
|总线地址冲突|i2c-addr-conflict.json|2|I2C-03，两台设备同为 0x48|
|资料缺失|i2c-addr-incomplete.json|3|I2C-06，缺地址时保留待确认|
|约束求解|upgrade.json + uart-pins.json|0|改动两根信号线，solved.json 接线与 rewired.json 一致|
|锁定无解|upgrade.json + uart-blocked.json|2|无解，不生成 wiring.csv 和 solved.json|
|改版影响|uart.json → upgrade.json|2|12 项针脚差异，2 根旧线受影响，建议可解，当前输入仍有冲突|

打开本轮的 index.html 可筛选失败项，检查逐项日志与通过案例的原始报告。summary.json 包含预期退出码、实际退出码、核验结果、文件清单和失败原因。某一项失败时会继续执行其余案例。验收脚本全部通过时返回 0，否则返回 1。单项退出码 2 或 3 是上表所列的预期工程结论。使用外部 Python 复测完整评审包时，在包根目录追加 `--exe EEMind-Windows-x64/EEMind.exe`。

四个审查案例各核验 2 个文件，可解案例 8 个，无解案例 4 个，改版案例 11 个，总共 31 个。缺文件、无解仍生成接线表、复验记录为空或针脚变更分类不符均应导致对应案例失败。

## 数据来源与边界

- [工程接入](phase2.md)记录真实接口样板的只读采集。公开的 boards.json 为脱敏快照。接口角色、电压、需求电流、设备地址与线束关系由清单声明。离线复现不会读取用户工程。
- [审查基准](phase3.md)为 127 个构造案例，[求解验证](phase4.md)为 144 个独立穷举对照。结果仅说明这些用例的表现。尚未进行整机上电或量产验证。
- [版本对比](compare.md)按显式标识对齐。求解范围为指定的点对点连接器，不能代替 PCB 布局检查、机械防呆、线径选型或完整安全审查。不会自动写回原工程。
- 见[逐阶段目标验收表](../ACCEPTANCE.md)和[真实开发记录](https://github.com/xue1tao/EEMind/commits/main/)。
