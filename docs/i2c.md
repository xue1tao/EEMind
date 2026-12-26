# I²C 线序与 7 位目标地址检查

本文说明第三阶段新增的 I²C 离线审查规则、输入结构、复现样例及未覆盖边界。以下所有 I²C 清单均复用 [boards.json](../examples/phase2/boards.json) 中的脱敏 `EEMind-Sensor` 网表子集（J1 第 2 针为 `I2C_SDA`、第 3 针为 `I2C_SCL`），线束、端子声明与器件地址均为**测试假设（构造案例）**，不代表实物测量结果。

## 可运行样例

在仓库根目录执行 `python -m eemind topology --system <清单路径> --strict`（若系统未配置全局 `python`，可沿用本地 Python 3.12 解释器）。

|清单|场景（测试假设）|预期命中规则|严格模式退出码|
|---|---|---|---|
|`examples/phase2/i2c.json`|两块 `EEMind-Sensor` 直通，仅声明端子角色|SDA/SCL 组各输出 `I2C-02`（未检查地址与上拉）|0|
|`examples/phase2/i2c-swap.json`|两块 `EEMind-Sensor` 的 SDA 与 SCL 交叉接线|两个连通组均报 `I2C-01` 并列出相应端点|2|
|`examples/phase2/i2c-addr-ok.json`|总线 1 同总线不同地址（`0x48`/`0x49`）；总线 2 控制端 + `0x48`（不同总线同地址）|仅输出 `I2C-02` 范围说明，无冲突|0|
|`examples/phase2/i2c-addr-conflict.json`|两台不同目标设备共用同一对 SDA/SCL 连通组且地址均为 `0x48`（72）|报 `I2C-03` 冲突并列出冲突地址与端点|2|
|`examples/phase2/i2c-addr-incomplete.json`|两台目标设备同总线，其中 `sensor_b/U1` 缺少 `address`|报 `I2C-06` 待确认|3|

## 可选的 `i2c_devices` 声明格式

旧清单无需修改。如需审查 7 位目标地址冲突，可在系统清单顶层增加可选数组 `i2c_devices`：

```json
{
  "board": "sensor_a",
  "id": "U1",
  "role": "target",
  "sda": ["sensor_a", "J1", "2"],
  "scl": ["sensor_a", "J1", "3"],
  "address": 72,
  "source": "测试假设 · 器件数据手册地址 0x48"
}
```

- `id` 在同一板卡实例 `board` 内唯一；每台设备只记录一条，不把地址重复挂在 SDA/SCL 两个针脚上。省略 `board` 时取 `sda[0]`。
- `sda`、`scl` 须指向同一板卡实例内已存在的两个不同端子；`address` 为 7 位整数（`0..127`），可省略或为 `null` 表示待确认。
- `role` 可选 `target`（默认）、`controller`（不得填 `address`）、`mux`；经由多路复用器接入的设备可填非空字符串 `via_mux`。
- 输入校验拒绝布尔值（`true`/`false`）、越界或非整数地址、悬空板卡/端点引用、跨板或同针 `sda`/`scl`、重复 `(board, id)` 及未知字段。

## I²C 规则与边界

|编号|级别|含义|
|---|---|---|
|`I2C-01`|error|同一连通组同时出现已声明的 SDA 与 SCL，列出相应端点|
|`I2C-02`|info|仅确认同类线序未交叉或同总线 7 位地址未见冲突，同时注明未检查项（不笼统判定整条总线通过）|
|`I2C-03`|error|两台及以上不同目标设备共用同一对实际 SDA/SCL 连通组且 7 位常规地址相同|
|`I2C-04`|unknown|设备绑定的 SDA/SCL 端点缺少声明、声明过期、命名冲突或角色与 SDA/SCL 不符|
|`I2C-05`|unknown|仅跨板连通单根信号线、仅共用单线而另一线不同组，或所在组已有线序/接口冲突|
|`I2C-06`|unknown|目标设备缺少地址，或地址落入保留段（`0x00–0x07`、`0x78–0x7F`）|
|`I2C-07`|unknown|总线包含 `role="mux"` 设备或目标设备声明 `via_mux`，静态模型无法判定分时通道隔离|

### 已知未实现边界

- 未实现 10 位 I²C 寻址、保留地址/广播地址语义解析与动态地址分配（如 SMBus ARP、上电重映射地址引脚）。
- 未检查上拉电阻阻值、总线电容、速率模式（Standard/Fast/Fast-Mode Plus）、电平域兼容与开漏驱动能力。
- 未建模多路复用器/总线开关的寄存器通道切换状态，涉及多路复用器时统一标为待确认。
- 未对无跨板连线但同名网络/同位号的不同板卡作合并；仅按拓扑计算得到的实际连通组 `(SDA组, SCL组)` 判定。
