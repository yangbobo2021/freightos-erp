<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# clientbills: 客户账单与异议

## 意图

让客户核对已开立运费账单及实际未结金额，异议直达货代财务。

## 外部行为

### clientbills-1

当财务指定门户账单接收人时，系统应逐行核实已开立应收账单的实际客户、往来方及该联系人的整户账单权限。

### clientbills-2

当财务核对预览并发布时，系统应固定对客账单原文和校验值，保留接收人、发布和撤回记录，不将发布或浏览视为客户收妥。

### clientbills-3

当接收人查阅时，系统应限制在本人当前可见的已发布账单，排除预估、成本、总运单、内部依据及银行凭据。

### clientbills-5

当客户查看账单时，系统应分别列出原账单、获批更正、核销及冲回和当前未结余额，支持按币种、到期和争议状态筛查并打印。

### clientbills-6

当客户签收或对未结账单提出异议时，系统应重新核实余额和版本，在原账单登记凭据，发生异议时停止整单核销并提醒经办财务。

### clientbills-7

当财务处理客户提出的异议时，系统应将对客回复与内部处置依据分开记录，向提交该异议的收件人展示答复。

## 验证

### clientbills-4

集成测试应以多票账单、供应商、同单位其他联系人、跨客户、资格变更和撤回验证范围 [[clientbills-1](#clientbills-1)]、版本 [[clientbills-2](#clientbills-2)] 与披露字段 [[clientbills-3](#clientbills-3)]。

### clientbills-8

系统测试应验证账单更正与结算明细 [[clientbills-5](#clientbills-5)]、余额变化或异议时的操作限制 [[clientbills-6](#clientbills-6)] 和对客答复范围 [[clientbills-7](#clientbills-7)]。
