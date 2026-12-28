# P7.8 · 连接器智能选型与采购 BOM 初稿

根据多板工程中的板端连接器型号、针数、针距、已声明电流/电压以及导线线径，基于离线厂商手册与配套表目录推荐配套线端插头壳体、压接端子与标准线材，形成可核对的采购 BOM 初稿。

## 核实边界

- **已核实 (`verified`)**：板端原厂型号精确命中离线目录中的厂商配套表，针数匹配，且已声明线规、电流与电压均在配套端子和壳体的额定范围内。
- **候选 (`candidate`)**：仅凭封装特征、系列关键字或标称针距命中目录，或尚未确认原厂板端料号。**同系列、同针距不单独作为配套证明**，必须核对原厂手册后才可确认。
- **资料不足 (`insufficient`)**：缺少板端型号且无可用封装/针距特征，或板端型号未收录于当前离线目录。
- **不兼容 (`incompatible`)**：已声明线径超出压接端子适用 AWG 范围、端口电流或电压超过连接器额定值、针数不符或手工指定了跨系列壳体/端子。
- **直接对插 (`direct_mate`)**：已在 `harness.mates` 中声明为板对板直接对插的端口，不生成线端壳体、压接端子及线材采购项。
- **商业字段约束**：离线目录不包含实时库存与价格，导出与界面均明确标为「未查询」，绝不编造库存或单价。

## 离线目录覆盖

目录定义在 `eemind/catalog.py`，每条配套关系均注明厂商手册编号与版本：
- JST PH (2.0 mm, E-PH-2023 Rev. 2023.11)
- JST XH (2.5 mm, E-XH-2023 Rev. 2023.11)
- JST GH (1.25 mm, E-GH-2023 Rev. 2023.09)
- Molex PicoBlade (1.25 mm, PS-51021-024 Rev. K)
- Molex Micro-Fit 3.0 (3.0 mm, PS-43045 Rev. AM)
- Harwin M20 (2.54 mm, C005XX Issue 27)
- Phoenix Contact MC 1,5 (3.81 mm, Rev. 2024-05)
- Amass XT30 (5.0 mm, V2.1)
- UL 758 (UL1007 / UL1015 / UL3135) 标准铜线目录（AWG 30–12）

## 复现命令与预期结果

```powershell
# 1. 对默认 2.54mm 排针示例执行严格选型（仅凭封装/针距命中候选，预期返回 3）
python -m eemind select --system examples/phase2/rewired.json --strict

# 2. 非严格模式输出 selection.json 与 bom_draft.csv（库存、单价均标为“未查询”）
python -m eemind select --system examples/phase2/rewired.json

# 3. 单元测试（覆盖已核实、候选、资料不足、线径/电流不兼容、直接对插豁免及导出回读）
python -m unittest discover -s tests -p test_selection.py -v
```

在工作台打开任意工程，点击拓扑栏「工程套件 → P7.8 连接器选型与 BOM」，可为各端口录入原厂板端型号（如 `B4B-XH-A`）、设置端子备品数、实时重新匹配、导出 `bom_draft.csv` 并保存独立工程副本。
