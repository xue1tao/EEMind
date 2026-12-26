# EEMind-Main 接口验证片段

本目录保留嘉立创专业版 4.1.140.8cc86230 实际 JLCEDA 网表的最小子集。保留 version、器件键、必要属性和原始 pinInfoMap，去除工程标识、设计规则和无关库信息。expected.json 按接线设计独立编写。

Schematic1 的 P1 页面放置两个 C124378 单排四针插针。左侧 J1 镜像，右侧 J2 默认方向。用 SourcePin.getGeometry 读回端点后按同号直连，四条线依次标为 GND、UART_TX、UART_RX、VCC_3V3。使用 SourceDocument.waitForPersistReady 确认落盘，再用 Document.waitForAllDocsConsistent 等待拓扑就绪。

这是板内接口验证样板。网络名称表达测试意图，不能推断实际信号方向、电压容限或 MCU 功能。两个插针的电气方向在库中均为 Undefined。
