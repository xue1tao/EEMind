# P7.11 · 专业线束工程图

基于同一份多板工程的端点、物理针号、观察方向（正视/背视）、P7.8 已核实壳体/端子与剥线依据、P7.10 分支长度及工艺说明，生成可打印的 `drawing.html` 与结构化 `drawing.json`。

## 核对内容与边界

- **多分支总图**：自动按端口对归类分支，绘制主干分支点（`JNC-01`）、各分支尺寸标注、线号集合、两端连接器壳体/端子/剥线长度与观察方向，并对长标签自动换行防重叠。
- **与视图和记录一致**：正视/背视针序与装配图完全一致；直接对插触点明确标为「直接对插 · 不裁线」。
- **工艺依据核实**：长度公差、护套规范、线号标签、压接检验标准及各端口剥线长度（优先取自已核实端子手册或显式 `strip_overrides`）若缺失，一律显式标为「待确认」，不隐式补填。
- **打印分页**：内置 `@page { size: A4 landscape }`、`thead { display: table-header-group }` 与卡片/标题栏防断页规则，适配浏览器打印与另存 PDF。

## 复现命令与预期结果

```powershell
# 1. 存在电气冲突时严格模式拒绝（预期返回 2）
python -m eemind drawing --system examples/phase2/upgrade.json --strict

# 2. 缺少工艺依据时严格模式拒绝（预期返回 3）
python -m eemind drawing --system examples/phase2/rewired.json --strict

# 3. 单元测试（覆盖待确认标记、多分支、长标签、观察方向、已确认工程图与严格退出码）
python -m unittest discover -s tests -p test_drawing.py -v
```
