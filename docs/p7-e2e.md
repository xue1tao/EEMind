# P7.8–P7.13 全流程离线复现指南

本指南使用同一离线三板多分支案例 [`examples/phase2/p7-e2e-harness.json`](../examples/phase2/p7-e2e-harness.json)（配套合成快照 `examples/phase2/p7-e2e-boards.json`，针距 2.50 mm），依次走通连接器选型与 BOM（P7.8）、载流与压降（P7.9）、长度与空间规划（P7.10）、专业线束工程图（P7.11）、生产文件包（P7.12）及通断测试验收（P7.13），并演示参数联动与异常拦截。

## 1. 一键命令行全流程复验（严格模式预期全部返回 0）

```powershell
python -X utf8 -m eemind topology    --system examples/phase2/p7-e2e-harness.json --strict
python -X utf8 -m eemind select      --system examples/phase2/p7-e2e-harness.json --strict
python -X utf8 -m eemind ampacity    --system examples/phase2/p7-e2e-harness.json --strict
python -X utf8 -m eemind route       --system examples/phase2/p7-e2e-harness.json --strict
python -X utf8 -m eemind drawing     --system examples/phase2/p7-e2e-harness.json --strict
python -X utf8 -m eemind manufacture --system examples/phase2/p7-e2e-harness.json --strict
python -X utf8 -m eemind testplan    --system examples/phase2/p7-e2e-harness.json --strict
```

在仓库原路径运行时，CLI 自动选择这份合成快照。把样例复制到其他目录后，请显式传入 `--snapshots examples/phase2/p7-e2e-boards.json`。用原始 `boards.json` 的 2.54 mm 封装执行同一选型或生产命令，应返回 2 并拒绝确认导出。示例用于验证软件行为，不能证明实际板卡的连接器配套或线束实测合格。

## 2. 工作台交互复现（含参数变化联动与异常拦截）

1. 启动工作台：`python -m eemind ui`。
2. **异常拦截验证**：在默认「主控改版」（含 2 项 UART 冲突）点击「工程套件 → P7.12 生产文件包」，可见顶部标红「冲突拦截 · 禁止作为已确认生产文件导出」，且「导出已确认生产文件包」按钮处于禁用状态。返回拓扑审查。
3. **载入全流程案例**：点击「导入工程 → P7 全流程示例 → 导入并审查」，确认审查表 0 冲突、0 待确认。
4. **P7.8 选型与 BOM**：点「工程套件 → P7.8 连接器选型与 BOM」，确认 4 个端口经 `B4B-XH-A` 精确匹配为已核实（`XHP-4` + `SXH-001T-P0.6`），库存与单价均明确标为「未查询」，可导出 `bom_draft.csv`。
5. **P7.9 载流与压降**：切至「P7.9 载流与压降」，核对 `MIL-W-5088L` 载流标准表、环境温度、成束降额及 `W04` / `W06` 回路压降与损耗计算。
6. **P7.10 参数变化联动**：切至「P7.10 长度与空间规划」，将 `comm` 板卡 X 坐标由 `220` 改为 `620` 后点「重算并联动压降」：
   - 预期 `W01–W04` 路径长度增加 `400 mm`，`W04` 联动压降同步增大；
   - `W02` 人工确认值 `420 mm` **保持不变**，并因短于新路径长度而标红提示「人工值短于路径长度（风险）」。
   - 将 `comm` X 坐标恢复为 `220` 并重算。
7. **P7.11 工程图纸**：切至「P7.11 专业线束工程图」，点击打开 `drawing.html`，核对多分支主干点 `JNC-01`、两端观察方向（正视/背视）、端子型号、剥线长度、加工说明与标题栏。
8. **P7.12 生产文件包**：切至「P7.12 生产文件包」，点击「导出已确认生产文件包」，核对顶部提示「回读交叉核对通过」及 6 份产物下载链接。
9. **P7.13 测试与验收**：切至「P7.13 测试与验收」，确认当前构造样例标明「构造验证数据（非实物实测）」，分别点击「重置未测」（预期：未测不得判合格）、「构造: 断路」、「构造: 短路」、「构造: 错接」，核对缺陷精确追溯至具体端点，导出 `test_report.html`、`continuity_table.csv` 与 `miswire_matrix.csv`。

## 3. 自动化测试入口

```powershell
python -X utf8 -m unittest discover -s tests -p test_p7_e2e.py -v
node tools/engineering_smoke.cjs http://127.0.0.1:18592
```
