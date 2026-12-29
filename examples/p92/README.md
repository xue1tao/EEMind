# P9.2 · 循迹机器人数据来源

[bsce26023/Line-Following-Robot](https://github.com/bsce26023/Line-Following-Robot/tree/7a53e61e777b7cfa1d810d95e8bca8118666190a) · [MIT 许可](LICENSE) · Copyright (c) 2026 bsce25025

`evidence.json` 是从指定版本提取的数据，含文件摘要、PCB 焊盘网络、原理图位号与封装、两端 J1 焊盘坐标和固件常量。按项目主文件名选用 PCB/PCB.kicad_pcb 与 Sensor Array/Sensor Array.kicad_pcb，不混用 PCB (1) 和备份。复提取时在 EEMind 根目录执行以下命令，参数为包含该提交的本地上游 Git 仓库。输出文件须不存在。

```powershell
python -m tools.robot_extract "上游仓库目录" --out recheck.json
```

该工具只处理这个固定版本的文件结构。它从 Git 对象读取数据，不运行固件，不读取工作树中的本地修改。跨板连接关系另作假设，原理图仅用于核对位号、封装和 J1 针号。
