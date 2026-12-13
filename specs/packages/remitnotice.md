<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# remitnotice: 客户付款通知与回款核验

## 意图

让客户交付跨账单付款通知，由货代财务核对银行入账和逐项分配，杜绝重复核销。

## 外部行为

### remitnotice-1

当获账单与付款通知授权的联系人提交时，系统应核对给该联系人的有效应收账单版本、币种、每张分配与总额，可附一份原始凭据。

### remitnotice-2

当已存在同一付款参考或凭据的待办或已处理通知时，系统应防止重复交件，允许客户撤回待核通知和在退回后另交更正件。

### remitnotice-3

当财务接收通知时，系统应列出待核原件、付款要素匹配线索、账单分配和可能对应的既有收款，不将客户声明计作银行回款。

### remitnotice-5

当财务核实已有流水时，系统应只允许关联本公司同客户、原币、总额和逐单有效核销均相符且尚未绑定的真实收款记录。

### remitnotice-6

当财务核实确有新到账时，系统应重查建议、状态、日期、余额及重复入账风险，要求独立的银行依据，按指定账单金额逐行原子核销。

### remitnotice-7

当核实不符时，财务应可向提交人反馈退回原因，内部依据和其他流水不得出现在客户界面。

### remitnotice-8

当已有核销被冲回时，系统应以有效分配更新双方所见的已核金额和状态，不覆盖原提交通知。

## 验证

### remitnotice-4

集成测试应验证跨票、附件、客户隔离与精度 [[remitnotice-1](#remitnotice-1)]、重复处理与撤回 [[remitnotice-2](#remitnotice-2)]、核实前余额及参考线索 [[remitnotice-3](#remitnotice-3)]。

### remitnotice-9

系统测试应验证已有收款关联 [[remitnotice-5](#remitnotice-5)]、按客户分配核销 [[remitnotice-6](#remitnotice-6)]、退回范围 [[remitnotice-7](#remitnotice-7)] 和冲回后有效额 [[remitnotice-8](#remitnotice-8)]。
