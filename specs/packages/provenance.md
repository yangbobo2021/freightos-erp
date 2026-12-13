<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# provenance: 模型取值与人工裁决

## 意图

让经办人在业务上下文中看清模型提议的出处，保留可核实的信息和最终决定。

## 外部行为

### provenance-1

当经办人明确许可一次委托提取时，系统应仅向已启用的模型提供本次主题正文或粘贴原文。

### provenance-2

当模型返回候选字段时，系统应核查字段白名单、值的业务格式、摘录在当前原文中的位置和模型声明的不确定性。

### provenance-3

当模型拒绝、响应不完整或返回不符合结构的建议时，系统应明确报告失败并保留原始业务。

### provenance-5

当模型值与来源不一致或只有模型提供了有效原文片段时，系统应要求经办人确认取值或保留原状后再比价。

### provenance-6

当文本提议没有能在原件中找到的摘录时，系统应禁止直接采用该建议。

### provenance-7

当已复核来件的取值与提议不同或经办人此前已清空候选时，系统应保留经办人的决定。

### provenance-8

当用户重新使用已有解析时，系统应检查原操作者、机构、原文、来件标识与版本。

### provenance-10

当经办人查看提议时，系统应区分与本地一致、需要核实、来源矛盾、未找到出处和无法从图像定位文字的候选。

### provenance-11

当经办人复核单证、来件或直接委托时，系统应记录各字段采纳、保留或输入其他值的结果。

### provenance-12

当用户改用本地解析或继续处理历史方案时，系统不应重新向模型提交原文。

### provenance-14

当模型从装箱明细中选取单行数值作为整票件数、毛重或体积时，系统应排除未通过合计核对的取值。

## 验证

### provenance-4

集成测试应验证发送范围 [[provenance-1](#provenance-1)]、逐字段证据 [[provenance-2](#provenance-2)] 和拒绝与错误响应 [[provenance-3](#provenance-3)]。

### provenance-9

系统测试应核实显式裁决 [[provenance-5](#provenance-5)]、无出处建议 [[provenance-6](#provenance-6)]、已核实的值 [[provenance-7](#provenance-7)] 与复用限制 [[provenance-8](#provenance-8)]。

### provenance-13

系统测试应验证证据类型 [[provenance-10](#provenance-10)]、逐项决定 [[provenance-11](#provenance-11)] 和无重复提交 [[provenance-12](#provenance-12)]。

### provenance-15

集成测试应阻止以单行数值代替整票合计 [[provenance-14](#provenance-14)]。
