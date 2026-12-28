# P7.12 · 线束生产文件生成与放行门禁

汇总输出同一工程的完整线束生产文件包，并自动回读核对所有 CSV 文件与 P7.11 工程图纸的线号、端点、物料号、数量及总裁线长度。存在任何冲突或关键资料不全时，严格禁止作为已确认生产文件导出。

## 生成产物清单

|文件|内容说明|
|---|---|
|`procurement_bom.csv`|采购 BOM（插头壳体、压接端子及按裁线表精确汇总的线材总米数；库存与单价明确标为「未查询」）|
|`cut_list.csv`|逐根裁线表（线号、端点、线色、线径、路径长、预留量、裁线长、剥线长；直接对插标为「不裁线」）|
|`crimp_table.csv`|压接工艺表（逐端点对应壳体型号、端子型号、线径、剥线长度与压接依据）|
|`wire_labels.csv`|线号标签打印表（每根常规导线两端各 1 枚，含对端去向与标签工艺）|
|`assembly_sop.html`|可打印装配工艺单（六步标准工序、BOM 汇总与发布状态水印）|
|`drawing.html` / `drawing.json`|同步的 P7.11 工程图纸与结构化图纸数据|
|`manufacturing.json`|完整生产数据包与磁盘回读交叉校验结果|

## 严格放行门禁

- **冲突拦截（`--strict` 返回 2）**：电气或对插审查冲突、连接器/线规不兼容、载流/压降超限、人工线长短于空间路径。
- **关键资料不全拦截（`--strict` 返回 3）**：审查待确认、连接器仍为候选/资料不足、缺少裁线长度/线径/线色、载流未核实、工程图工艺依据待确认。
- **直接对插豁免**：`harness.mates` 声明的直接对插触点在裁线表中明确标为「不裁线（直接对插）」，压接操作数与标签数为 0。

## 复现命令与预期结果

```powershell
# 1. 存在电气冲突时严格模式拦截（预期返回 2）
python -m eemind manufacture --system examples/phase2/upgrade.json --strict

# 2. 关键资料不全时严格模式拦截（预期返回 3）
python -m eemind manufacture --system examples/phase2/rewired.json --strict

# 3. 单元测试（覆盖已确认生产包回读校验、直接对插不裁线、冲突与缺资料拦截）
python -m unittest discover -s tests -p test_manufacturing.py -v
```
