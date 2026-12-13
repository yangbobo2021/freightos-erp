<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# clientstatements: 期间对账与客户回执

## 意图

让客户和货代按同一份具名期间对账单完成核对，保留后补流水前后的不同版本。

## 外部行为

### clientstatements-1

当财务发布已保存的应收对账单时，系统应复核期末数据、币种、往来档案、含期初在内的单票及预款归属和指定收件人的整户账单授权。

### clientstatements-2

当客户按期间或原币查看已发布版本时，系统应展示期初、期间账款和预款变动、期末账龄与未结项目，允许打印和导出，不包含银行凭据、内部记录编号和授权外账单链接。

### clientstatements-3

当同一期间补录后重新交付时，系统应保留原交付内容并标识被后续版本取代的记录。

### clientstatements-5

当收件人确认或提出对账差异时，系统应在当前交付版本保存回复，单独提醒财务跟进差异，不影响单笔账款及其核销状态。

### clientstatements-6

当财务回复对账差异时，系统应保留核对依据并只向原门户收件人公开答复，允许客户再次核实或确认。

## 验证

### clientstatements-4

集成测试应验证期初归属与过时版本检查 [[clientstatements-1](#clientstatements-1)]、导出范围 [[clientstatements-2](#clientstatements-2)]、后补收款与不同版本不会混算 [[clientstatements-3](#clientstatements-3)]。

### clientstatements-7

系统测试应验证客户差异、原账款状态与待办 [[clientstatements-5](#clientstatements-5)] 和员工回复后客户确认的记录 [[clientstatements-6](#clientstatements-6)]。
