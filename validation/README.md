# P13.1 · 同一组 EEMind 任务的模型实测

[P14.7 工程验证](../docs/p147.md) · 额定余量、供电路径、复合故障和严格判卷变化。

[P13.3 兼容性复核报告](REPORT.md) 收录 **Codex、Antigravity（Gemini Neon）及 Claude Code（CC Switch 接入 deepseek-flash）三份操作记录**。每份均完成五项任务。五条 CLI 命令复跑一致，18 份导出匹配，五项结构化结论匹配。范围为模型操作本地工具和解释结果，不涉及云端模型 API 适配器。厂商归属仍需对照平台记录，竞赛认可情况以主办方审核为准。

[Codex 逐项记录](codex/README.md) · [脱敏证据](codex/evidence.zip) · [复核报告](codex/score.json) · [固定源码](https://github.com/xue1tao/EEMind/tree/b9376b0f5eb0ab73718f6bcc4a3ab26000c119d4)

Codex 在制作统一提示词前已运行原始命令并见过参考结论。本轮可用于验证工具操作，不用于比较不同模型的盲测成绩。后续统一测试相同的 UART 审查、改线、锁定无解、电流预算和 I²C 地址冲突五项任务。

## 给每家模型的操作

1. 下载 [EEMind-P13.zip](https://raw.githubusercontent.com/xue1tao/EEMind/work/codex-p9/validation/EEMind-P13.zip)，每家每轮都重新解压到独立空目录。准备 Python 3.12，无需安装依赖。选择能在本地读写文件并运行终端的模型工具，打开仅含该测试包的工作区，新开对话。不要提供复核包、仓库全文或其他模型答案。
2. 在含 agent.py 的目录中使用下面这段话。也可以直接粘贴包内 [PROMPT.md](PROMPT.md) 全文。记录实际模型选择、厂商、时间和运行过程。脚本本身不调用模型服务。
3. 保留 evidence.zip、完整对话、模型选择界面及命令结果截图。遇到中断保留原目录，另开新轮次。纯聊天工具无法运行时登记为未执行。

> 请完整读取当前目录的 PROMPT.md，按原文逐项实际执行并保存证据。仅在当前测试目录操作，不联网、不模拟执行、不查阅参考答案。最后告诉我结果和 evidence.zip 的位置。

## 操作者复核

另行下载 [P13-review.zip](https://raw.githubusercontent.com/xue1tao/EEMind/work/codex-p9/validation/P13-review.zip)，解压到独立目录。用可信包内的 verify.py 读取证据，详见[复核说明](REVIEW.md)。在 verify.py 所在目录运行，路径换成实际位置。

```powershell
python -X utf8 verify.py "../厂商A/第1轮/evidence.zip" "../厂商B/第1轮/evidence.zip"
```

每轮单独保存复核输出和原始证据，手工核对 note 中的工程建议。下表按操作记录登记。公开前检查姓名、账号、密钥、私有路径及聊天内容，原件留在本机。相同厂商的不同工具只计一次，不能仅凭自报字段或自动得分确认厂商。

| 厂商及模型 | 平台与日期 | CLI 复跑 | 结构化回答 | 证据与限制 |
|---|---|---|---|---|
| OpenAI，具体部署版本未独立核验 | Codex，2026-12-30 | 5/5 | 5/5 | [记录](codex/README.md)，未附平台截图 |
| Google（包内自报），Gemini Neon（界面与操作者确认） | Antigravity，2026-12-30 | 5/5 | 5/5 | [证据](round-01/evidence.zip) · [评分](round-01/score.json) · [身份与建议复核](REPORT.md) |
| DeepSeek / deepseek-flash（操作者确认，界面与自报冲突） | Claude Code，2026-12-30 | 5/5 | 5/5 | [证据](round-02/evidence.zip) · [评分](round-02/score.json) · [复核结论](REPORT.md) |

## 从源码复现

在当前参赛版本仓库根目录使用 Python 3.12。第一条复核所附证据，第二条覆盖便携包与拒绝篡改等回归测试。P14.2 起，仓库入口先校验 P13-review.zip 的固定摘要，再在临时目录运行原版复核器。历史证据仅代表 P13.1 版本。若要重新生成两份分发包，请在 86ff1bf 对应的独立目录执行 validation/build.py，保留原包与指纹。

```powershell
python -X utf8 validation/verify.py validation/codex/evidence.zip validation/round-01/evidence.zip validation/round-02/evidence.zip
python -X utf8 -m unittest discover -s tests -p test_agent_validation.py -v
```

## 三轮原始盲测及 P14.6 回归

[工程说明与复现](../docs/p146.md) · [分轮汇总](p146-summary.csv)。各轮保留原始核心分母，第三轮额外统计必要事实和最优解等严格要求。

## 两轮工程黑盒测试

[判卷与回归说明](../docs/p144.md)及[逐题状态](p144-regression.csv)独立于上文的模型操作记录。题库和原始日志不随仓库分发。
