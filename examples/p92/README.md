# P9.2 · 循迹机器人数据来源

[bsce26023/Line-Following-Robot](https://github.com/bsce26023/Line-Following-Robot/tree/7a53e61e777b7cfa1d810d95e8bca8118666190a) · [MIT 许可](LICENSE) · Copyright (c) 2026 bsce25025

`evidence.json` 是从指定版本提取的数据，含文件摘要、PCB 焊盘网络、原理图位号与封装、两端 J1 焊盘坐标和固件常量。按项目主文件名选用 PCB/PCB.kicad_pcb 与 Sensor Array/Sensor Array.kicad_pcb，不混用 PCB (1) 和备份。复提取时在 EEMind 根目录执行以下命令，参数为包含该提交的本地上游 Git 仓库。输出文件须不存在。

```powershell
python -m tools.robot_extract "上游仓库目录" --out recheck.json
```

该工具只处理这个固定版本的文件结构。它从 Git 对象读取数据，不运行固件，不读取工作树中的本地修改。跨板连接关系另作假设，原理图仅用于核对位号、封装和 J1 针号。

## 如何复验

完整评审包双击 `一键验收.cmd`，打开扩展复验中的循迹机器人报告。源码直接运行 `python -X utf8 -m tools.robot_check`。每次另建目录，包含 index.html、report.json、system.json、boards.json。后两份文件可离线导入 EEMind 工作台，含 J1 接口、主控 A1 引脚和假设接线，供电方向依据说明与网络名推定。

新增 [P9.3 通用引脚审查](../../docs/p93.md)。报告目录还包含 pinmap.json、pincheck.html、pincheck.csv、pincheck.json。通用检查在显式绑定下复核 12 个信号，独立于 P9.2 的 16 针假设对照。

## 实测范围和结果

- 主板 20 个封装、阵列 40 个封装。两端 J1 均为 1×16、2.54 mm。主板顶层旋转 90°，阵列底层旋转 −90°。器件面视图从左向右分别为 1 到 16 和 16 到 1。不能仅凭视图断言线束反接。
- 上游说明提到 16 个传感器，PCB 实际有 12 个 TCRT5000。逐一核对 C1 至 C12 的两端网络与 U1 至 U12 的集电极。Sensors.h 声明 12 路采集。按 J1 同号直连假设，第 4 至 15 针连接 GPIO0 至 GPIO11。
- encoders.h 为左右编码器指定 GPIO12 和 GPIO14。前者连主板 J1.3，假设直连时接阵列 /E 的 12 个 CATH 端。后者连 TB6612FNG_R1.8。motors.h 将 BIN1、BIN2、STBY 指向 GPIO20、21、22，PCB 上对应 Motor2.3、Motor4.3 和仅 A1.29。须核对固件版本、驱动小板引脚和外部跳线。
- 阵列原理图存在 H3、H4 和 SW2，PCB 未见同名位号，另有 SW。未自动合并。未运行 KiCad DRC、仿真、固件或上电测试，未验证板上实际导通。该案例不经过嘉立创工程转换。
- 构造故障按两种方法判断。互换 1、2 针由 EEMind 电源规则拦截。互换 4、5 针与整排反向通过项目专用的预期映射比较识别，两者的通用诊断仍为资料不足。基准接线也是待核实状态，不能据此生产。

上游文件以固定提交的 Git 对象为准。二次提取后可用 Python 的 json.load 比较两份对象。工具只读取设计文件和固件声明，不执行外部程序代码。
