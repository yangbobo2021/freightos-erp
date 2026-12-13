<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# creditnotes: 供应商贷项识别与核销

## 意图

在应付核对时识别供应商退费与贷项，保留每张原单的独立依据。

## 外部行为

### creditnotes-1

当财务接收供应商贷项通知时，系统应按原件去重，支持指定类型、从文字或表头识别贷项凭据，分别保留贷项编号与原应付账单号。

### creditnotes-2

当贷项原件使用负号或括号表示冲减时，系统应标注符号处理，保持原件供核查，并阻止将冲减金额转为新增应付。

### creditnotes-3

当贷项凭据同时包含扣减和收费行或存在合计与税额不符时，系统应要求先核清各项及方向。

### creditnotes-4

当原件类型识别有误且从未送审时，财务应可说明依据并重新分类，保留原件，明确标注的贷项不得改作新增应付。

### creditnotes-6

当财务确认贷项明细时，系统应仅在本公司同供应商同币种原应付账单中查找候选，展示单票、费用、当前有效金额、可冲减余额及推荐依据。

### creditnotes-7

当原单包含多个费用、已有部分核销或发生过更正时，系统应检查合并后的冲减金额与税额，要求财务为人工改配和合并提供理由。

### creditnotes-8

当原单处于付款申请、审批、已撤销状态或匹配后改变时，系统应停止沿用此前方案。

### creditnotes-10

当一份贷项指向多张原账单时，系统应将原件、建议、核对值、人工选择、凭据和各原账单的更正关联，锁定涉及的原单，独立复核前不得变更余额。

### creditnotes-11

当另一位有权人员复核时，系统应整份批准或退回，在批内任意对象验证失败时保持全部余额不变，禁止拆分审批或重复使用同一凭据编号。

### creditnotes-12

当发起人撤回或复核人退回时，系统应恢复原账单的可操作状态，保留历次记录并允许重新核对该原件。

## 验证

### creditnotes-5

系统测试应验证中英文和表格的来源识别 [[creditnotes-1](#creditnotes-1)]、金额方向 [[creditnotes-2](#creditnotes-2)] 与税额冲突 [[creditnotes-3](#creditnotes-3)]、重新分类 [[creditnotes-4](#creditnotes-4)]。

### creditnotes-9

集成测试应验证原单权限与匹配依据 [[creditnotes-6](#creditnotes-6)]、核销与合并 [[creditnotes-7](#creditnotes-7)]、版本重算 [[creditnotes-8](#creditnotes-8)]。

### creditnotes-13

系统测试应核对多票关联 [[creditnotes-10](#creditnotes-10)]、整批原子复核与重试 [[creditnotes-11](#creditnotes-11)]、退回或撤回 [[creditnotes-12](#creditnotes-12)]。
