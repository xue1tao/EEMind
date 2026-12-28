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

## P7.14 记录归属与实测条件

先从当前设计导出 `test_record_template.json`，保留其中的 `plan_id`。实测通过要求填写测试员、仪表、时间、每根导线的实测阻值，并确认隔离测试完成。开路可直接填 `connected: false`。布尔值必须使用 JSON 的 true 或 false。比较门限时使用原始数值。错接和短路需指定故障对端。切换来源会清空表单，避免把构造值带进实测。

判定实物通过时请检查 `field_accepted`。构造用例允许返回 `overall_status=pass` 和退出码 0，但 `field_accepted` 始终为 false。仅预期数据不会参与通过判定。端点顺序、工程参数或来源改变后，绑定的旧记录会显示失效。旧版未绑定实测记录不能直接通过，请用当前模板重新核实。计划标识用于匹配工程，不能认证人工输入或替代仪表校准。

## 复现命令与预期结果

```powershell
# 1. 无实测记录时生成测试计划与空白模板，严格模式因存在未测项返回 3
python -m eemind testplan --system examples/phase2/rewired.json --strict

# 2. 带实测记录复验（全项通过返回 0，任一断路/短路/错接返回 2）
python -m eemind testplan --system examples/phase2/rewired.json --records <records.json> --strict

# 3. 单元测试（覆盖正常、断路、短路、错接、未测、数据来源区分及 CLI 退出码）
python -m unittest discover -s tests -p test_testing.py -v
```
