# 把已有工程接入 EEMind

`prepare` 从板卡生成可编辑草稿。每次运行新建一个目录，保留上一轮结果。以下命令在仓库根目录用 Python 3.12 执行，v1.0.1 免安装版还没有此命令。

## 选择一种输入

每个 `--project` 定义一块板，等号左边是实例 ID，右边是工程名。实例 ID 只用英文字母、数字、下划线或连字符。两个实体可以共用同一工程，实例 ID 必须不同。版本对比时保留同一位置的实例 ID。

### 本机嘉立创工程

先保存并关闭目标工程窗口，启动嘉立创 EDA 专业版桌面客户端。运行 `lceda-pro doctor`，核实 `ok`、`connected`、`versionMatch` 和 `resultChannel` 都为真。将下方的样板名替换成自己的本地工程名。

```powershell
python -m eemind prepare --from-eda --project main=EEMind-Main --project comm=EEMind-Comm
```

工具按[嘉立创 CLI 指南](https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md)使用半离线隐藏会话。每个工程在配置根目录下须唯一匹配 `工程名/工程名.eprj3`，显示名与工程名一致。客户端读取同一原理图的全部图页、网表和 DRC。程序检查回执和落盘日志，关闭并复查本次创建的会话。已有工程窗口不会被接管。日志保存在首个工程根目录的 `.eemind-phase7/run-*`。

采集脚本不保存原理图或 PCB。实测客户端打开工程时可能更新 `.eprj3` 文件。如果需要原目录字节不变，请使用已有离线快照或在工程副本上采集。

目前仍要求单原理图、位号唯一、图页位号与网表一致。多单元共用位号或排除部分器件时，先检查差异。手动指定连接器也不会绕过图页核对。

### 独立 JSON 网表

每个不同工程提供一份 JLCEDA 2.0.0 JSON 网表，扩展名可用 `.json` 或 `.net`。带空格时给整个参数加引号。下面用仓库样例，只选择 J1 的 4 个针脚。

```powershell
python -m eemind prepare --project "main=主控 板" --netlist main=examples/phase1/netlist.json --connector main=J1
```

独立网表无法核对所属工程、图页或 DRC，程序会标注原理图未知，保留空图页来源和未知 DRC 数量。请自行核对文件与板卡的对应关系。不要传入工程文件、其他网表格式或完整 CLI 日志。

### 已有快照

以下命令无需启动嘉立创客户端，可离线复现六个接口样板。

```powershell
python -m eemind prepare --snapshots examples/phase2/boards.json --project main=EEMind-Main --project rev=EEMind-Main-V2 --project comm=EEMind-Comm --project sensor=EEMind-Sensor --project motor=EEMind-Motor --project power=EEMind-Power
```

## 核实连接器和接线

命令打印已生成文件的绝对路径。源码版默认输出到 `artifacts/prepare-*`，可用 `EEMIND_OUTPUT_DIR` 改变父目录。

|文件|如何使用|
|---|---|
|`connectors.csv`|每针一行。核对板卡、图页、位号、针号、网络、物料和封装。用表格软件打开时将针号列设为文本，保留前导零。|
|`boards.json`|只包含选中范围的接口快照。保留针脚、电气网络、已知 DRC 条数及可用的焊盘坐标，去除编辑器内部 ID、其他器件和 DRC 详情。|
|`layout-candidates.json`|有几何记录时生成，包含[原始焊盘和针位候选](pcb-layout.md)或需人工配置的原因。共享前检查板上坐标和项目名称。|
|`system.json`|可编辑清单。板间连线初始为空，按实物补充 `wires` 和[电气声明](review.md)。|

自动候选来自位号和封装前缀，可能误选或漏选。可在原命令中追加 `--connector main=J1 --connector main=J2`，让 main 只选择这两个位号，其他板继续自动识别。手动选择时可指定非标准位号。若想增加快照范围外的器件，请从原工程或完整网表重新生成。

每根导线由两个端点构成。例如下方仅示范一根已核实的地线。实际使用时保留清单里的 `boards`，只替换 `wires` 数组。针号按字符串填写。

```json
{"wires": [[["main", "J1", "1"], ["comm", "J1", "1"]]]}
```

在[工作台](workbench.md#编辑清单副本)离线导入两个 JSON，或在仓库根目录运行 `python -m eemind topology --system "清单完整路径" --strict`，将引号内的内容换成命令打印的 system.json 路径。未填写线束时严格模式返回 3，表示跨板审查缺少信息。草稿生成成功只说明已解析并回读接口数据。

**分享前请检查内容。** 三份输出仍有工程名、位号、物料和网络名。原始 CLI 日志还可能含本机路径。不要把这些文件直接提交到公开仓库。

## 六个样板的实测结果

在嘉立创专业版 4.1.140.8cc86230 采集上述六个工程，共 7 个图页、14 个连接器、56 个针脚、28 组板内连接，DRC 条目合计 0。31 份 JSON 回执均成功，6 个自建会话全部关闭。客户端生成的快照与仓库快照构建出了相同拓扑。

再从这批回执中仅取出 JLCEDA 网表，以独立文件导入。排除图页来源后，针脚和连接分组一致。两种输入套用仓库的原版、改版清单与 UART 约束，均发现 12 项针脚差异和 2 根受影响导线，求解结果与 `rewired.json` 的线序一致。线束和声明来自案例，未测量实物。这六个工程均为接口样板，完整业务板的适配仍需另行验证。
