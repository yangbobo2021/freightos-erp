<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# roadintake: 智能取送受理与批量导入

## 意图

从业务原件准备提送委托，拒绝自动猜测有争议的字段，让经过核准的更正改善后续接单。

## 外部行为

### roadintake-1

当操作员选择客户并提供邮件附件、原文、单票或放行出库单时，系统应生成可核对的提送建议，逐项标记直接来源、依据记录、历史更正与待确认内容。

### roadintake-2

当来源间的地址、件重尺或时间有歧义时，系统应保留分歧，禁止擅自选定不可靠的值，并在确认时核对来源是否变化。

### roadintake-3

当操作员核实建议后建单时，系统应保存字段差异及来源，防止同一请求重处理，允许独立核准或撤回同客户的地点别名供下一次识别。

### roadintake-5

当用户提供批量表格时，系统应识别可用列、支持核对字段映射并检查所有订单、场所、时间窗及重复引用，报告错误行。

### roadintake-6

当用户确认导入时，系统应复算来源和当前约束，整批写入或全部回退，保留文件摘要与行号。

### roadintake-7

当同一客户使用相同表头重新上传时，系统应仅建议仍有效、无冲突的历史手工映射，展示依据批次。

### roadintake-8

当整批尚未排车时，系统应允许整批撤销并保留记录。

## 验证

### roadintake-4

系统测试应验证多来源提取与溯源 [[roadintake-1](#roadintake-1)]、冲突和变化处理 [[roadintake-2](#roadintake-2)]、历史修正及客户隔离 [[roadintake-3](#roadintake-3)]。

### roadintake-9

集成测试应核对列识别及逐行错误 [[roadintake-5](#roadintake-5)]、重复导入和过期预览 [[roadintake-6](#roadintake-6)]、历史映射 [[roadintake-7](#roadintake-7)] 与整批撤销 [[roadintake-8](#roadintake-8)]。
