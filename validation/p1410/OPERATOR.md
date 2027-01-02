# 多厂商实测操作单

每个客户端、模型和路由组合独立解压一次。仅向被测 Agent 开放 EEMind-Agent 目录。保留压缩包作为空白基线，切勿把源码仓库、父目录、其他厂商结果或整篇操作单上传给被测模型。

## L1 · Windows x64 基础任务

打开独立目录，复制同目录 PROMPT.md 正文。20 项完成后留下 evidence.zip。记录客户端版本、厂商、界面显示的模型名称、路由依据、测试时间及失败与重试。保留脱敏截图。客户端经转发服务接入时分别记录外壳和实际后端。原始 ZIP 留在本地，先检查再分享。没有终端权限请记为未测，禁止代填。

## L2 · 可选的 MCP 互操作

在另一个空白副本中，为支持本地 stdio 的客户端配置 EEMind-Agent 为工作目录。命令为该目录下 EEMind-Windows-x64/EEMind.exe 的绝对路径。参数按空格分项传递。

```text
mcp --system cases/T02/system.json --snapshots cases/T02/boards.json --constraints cases/T02/constraints.json --baseline EEMind-Windows-x64/examples/phase2/uart.json
```

如客户端不支持工作目录，改用各文件绝对路径。启动前确认仅使用可公开的脱敏样例。向模型单独发送以下内容。

> 请读 SKILL.md。通过已配置的 EEMind MCP 查询工具列表，检查当前改版工程与基线。核对板、原接线、变更、供电和一个实际诊断 ID，按已绑定约束求解、复查候选并取得内存报告。请提供每个工具的原始调用记录、revision、错误与重试，说明哪些问题可确定，哪些仍需人工确认。禁止修改文件、自动解锁或放行。若 MCP 不可用，停止并记为未测，不能用 CLI 替代本轮。

保留八个工具的调用与响应记录，核对 revision 一致。Skill 自动发现、手工读技能文件和 MCP 成功调用分开登记。

## L3 · 独立可选的 API 实测

仅由操作者自行决定是否调用、承担费用和授权发送脱敏摘要。CLI 操作完成无需调用 API。密钥只在本机通过环境变量配置，勿给模型或写入日志。支持的适配器名为 openai_compatible、anthropic_compatible、gemini_compatible，对应 EEMIND_OPENAI_API_KEY、EEMIND_ANTHROPIC_API_KEY、EEMIND_GEMINI_API_KEY。按实际账号确认服务、端点和模型。不要向中转地址传递其他厂商密钥。仅在获准发送本例且确认服务后，操作者可在空白副本自行替换花括号两项。

```powershell
.\EEMind-Windows-x64\EEMind.exe ask --system cases/T10/system.json --snapshots cases/T10/boards.json --query "输出侧还能增加200mA吗？引用供电路径与上游诊断。" --enable-ai --allow-upload --adapter "{适配器}" --model "{已确认模型}"
```

只接收脱敏后的 assistant_reply.json、响应时间、调用来源及用量佐证。若 actual_adapter 不符、execution_kind 不是 live_vendor_api、fallback_used 为真或没有调用佐证，均不计为已核实的在线成功。核实模型是否引用实际路径、是否误把局部差当作可增载量，不把流畅回答当作正确性证据。
