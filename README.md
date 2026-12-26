# EEMind——多板电气审查与智能线束生成平台

#嘉立创EDA AI生态热身赛

工具生态赛道。面向机器人多板联调，先从嘉立创 EDA 专业版读取各板端子的实际连接，再结合用户确认的接口约束和线束关系检查跨板冲突。核心功能应能离线分析已提取的数据，无需模型密钥。

## V0.0.1 运行方法

在仓库根目录使用 Python 3.12，无第三方依赖。前两条命令无需安装嘉立创客户端。

```powershell
python -m eemind replay
python -m unittest discover -s tests -v
python -m eemind live
```

replay 读取仓库内的脱敏网表，预期为 8 个针脚、4 个网络。测试命令应显示 15 项通过。

live 需要 Windows、已启动的嘉立创专业版和本地 [EEMind-Main 样板](examples/phase1/README.md)。在启动前保存并关闭该样板窗口。默认从用户文档目录 LCEDA-Pro/config.json 确认工程根目录，配置位置不同时可追加 `--config "D:/LCEDA-Pro/config.json"`。验证成功后打印报告路径，保留原始响应于工程根目录的 .eemind-phase1/run-* 子目录。失败时检查本轮返回值，勿把历史报告当成最新结果。

## 阶段进度

[第一阶段实测](docs/phase1.md) 与 [接口和架构决策](docs/architecture.md)。当前版本仅验证一个连接器样板，多板审查和线束生成尚在规划中。

首个里程碑要回答一个问题：能否从本地工程中稳定区分连接器的位号、物理针号、引脚名称与实际网络？用 EEMind-Main 的小规模原理图验证，关闭工程后重新读取，逐针核对。详见 [验收表](ACCEPTANCE.md)。

## 工程规划

主控板 EEMind-Main，电源板 EEMind-Power，电机接口板 EEMind-Motor，传感器板 EEMind-Sensor，通信板 EEMind-Comm，版本对照板 EEMind-Main-V2。名称代表计划范围，实际进度以验收表为准。

## 设计约束

- 通过 [嘉立创官方 CLI](https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md) 访问工程，仅关闭本次创建的会话。
- 板内网络以工程实例隔离。同名网络不会自动跨板合并。
- 供电能力、电平、接口角色和配接方向须有依据。缺失时标记待确认。
- 真实输入、人工预期、运行输出分别保存，不将日志中的本机路径和用户信息上传。
