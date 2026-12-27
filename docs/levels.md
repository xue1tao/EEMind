# P6.3 接口电平和电源负载下限

## 两个可复现的例子

打开工作台，选「电平裕量」并在 LVL-02 所在行点「查看裕量」。主控 TX 和通信板 RX 线序正确，但 TX 只保证达到 2700 mV，RX 要求至少 3000 mV。该方向的高电平裕量为 −300 mV，反向正常。尝试求解时，此示例无合规接线表。端子卡片上的来源和数字均为演示声明，未做实物测量。

![工作台显示驱动端与接收端的声明、高低电平裕量与输入上限余量](levels-evidence.png)

再选「负载下限」，在 PWR-08 行点「查看依据」。已知负载合计 650 mA，电源只能提供 500 mA。即使另一支路负载未知，仍可确定至少超出 150 mA。PWR-07 提醒补齐资料，PWR-08 给出超限证据。当已知合计未超限且仍有未知支路时，结果为待确认。去重和冲突处理见[供电规则](phase3.md)。

在仓库根目录分别运行以下命令。两例均应以退出码 2 结束，报告目录中的 `topology.json` 可复核对应的 `review` 项。

```powershell
python -X utf8 -m eemind topology --system examples/phase2/uart-levels.json --strict
python -X utf8 -m eemind topology --system examples/phase2/power-partial.json --strict
```

## 为自己的端子声明电平

参照[完整清单](../examples/phase2/uart-levels.json)，在端子声明中添加 `logic_mv`。请在 `source` 中记录手册版本、表格、供电、温度和负载条件，使用覆盖目标工况的保证值。每个值均为非负整数，单位 mV。每一端要完整填写对应的三个字段。

|端子|logic_mv 示例|约束|
|---|---|---|
|驱动端|`{"vol_max":300,"voh_min":2700,"vout_max":3300}`|vol_max < voh_min ≤ vout_max|
|接收端|`{"vil_max":800,"vih_min":3000,"vin_max":3600}`|vil_max < vih_min ≤ vin_max|

适用于共参考地的点对点数字连接。UART 限 TX → RX，GPIO 限推挽 OUT → IN。四线 SPI 用 `spi_role` 确定方向，MOSI、SCK、CS 从控制端到外设，MISO 反向。I²C 开漏、双向 GPIO 和 CAN 差分线不适用。上下限应来自允许工作条件，不能用绝对最大额定值代替。工具不检查瞬态、地偏移、时序、上电顺序或驱动电流。

同组无有效电平声明时沿用原有审查，未报告冲突不代表电平合格。仅一端提供参数或缺少明确的点对点关系时，LVL-01 提示待确认。已有接线错误的组先处理接线。字段缺失、方向不支持或参数关系错误会被输入校验拒绝。

|报告字段|计算方法|负值时的错误|
|---|---|---|
|high_mv|VOH min − VIH min|LVL-02 高电平保证不足|
|low_mv|VIL max − VOL max|LVL-03 低电平上限过高|
|headroom_mv|VIN max − VOUT max|LVL-04 超出允许输入上限|

前两项采用[TI 标准逻辑数据手册解读，第 57 页](https://www.ti.com/lit/an/szza036c/szza036c.pdf#page=57)的静态噪声裕量定义。第三项单独核对用户给出的工作上限。高、低电平任一裕量为零时报告 LVL-05，需人工复核。两者均为正且上限余量非负时给出 LVL-06。若同时命中多条，错误优先。求解器也对候选连接使用同一套复验规则。
