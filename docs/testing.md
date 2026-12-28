# P7.13 · 线束测试与验收

按线束预期连接自动生成逐根通断测试表、非连接端点对的错接/短路隔离检查矩阵以及空白实测模板，并对导入或录入的测试记录执行正常、断路、短路、错接与未测判定，将所有缺陷精确追溯至具体板卡/连接器/针号端点。

## 数据区分与判定规则

- **三类数据严格区分**：
  - `expected_only`：仅预期测试计划（未录入实测值）。
  - `constructed_demo`：构造验证样例（用于流程与缺陷判定演示，报告显著标明非实物实测）。
  - `field_measured`：实物实测记录（带测试员、仪表与时间元数据）。
- **未测不得判合格**：只要存在任意一条通断项未测或隔离/错接扫描未完成，总判定为 `incomplete`（未完成，严格模式返回 3），绝不输出合格结论。
- **缺陷精确追溯**：
  - **断路 (`open`)**：标出断路线号、两端点及对应网络。
  - **短路 (`short`)**：标出发生短路的异常端点对及各自所属线号。
  - **错接 (`miswire`)**：标出线号、端 A、预期端 B 及实际误接端点。

## 复现命令与预期结果

```powershell
# 1. 无实测记录时生成测试计划与空白模板，严格模式因存在未测项返回 3
python -m eemind testplan --system examples/phase2/rewired.json --strict

# 2. 带实测记录复验（全项通过返回 0，任一断路/短路/错接返回 2）
python -m eemind testplan --system examples/phase2/rewired.json --records <records.json> --strict

# 3. 单元测试（覆盖正常、断路、短路、错接、未测、数据来源区分及 CLI 退出码）
python -m unittest discover -s tests -p test_testing.py -v
```
