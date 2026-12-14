<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# receivables: 按期批量制单

## 意图

让财务在结算日集中准备不同客户的在办应收账单，保留运输依据、计费边界与独立复核。

## 外部行为

### receivables-1

当财务按机构日期准备应收时，系统应按预估录入截止日、运输方式、业务方向、单票进度、往来抬头和币种查找未登记且未占用的单票费用。

### receivables-2

当结算对象有歧义、登记资料失效、账期或地址不一致或已有专门核对单时，系统应单列原因和原记录入口并排除批量处理。

### receivables-3

当候选超过单张或单页容量时，系统应明确分页、分张、各币种金额和余量，不得静默截取或合计不同币种。

### receivables-5

当财务选择按客户或单票组单时，系统应按同一往来档案、账单地址、币种和账期出具明细，允许留后个别费用。

### receivables-6

当预览批量制单时，系统应根据原费率金额和人工核实的内含税逐行计算，列出客户、运输引用、到期日、各币种总额及待审核影响。

### receivables-7

当确认以草稿或送审方式办理时，系统应要求依据并复验当前机构、操作者、账期、费用、单票、往来档案和审核范围，整批生效或整批拒绝，重复确认可追认同一结果。

### receivables-9

当财务批量发起送审时，系统应要求明确核对抬头、金额、内含税及账期，保留逐单独立复核、退回、修订和撤销。

### receivables-10

当有权限的成员查看制单批次时，系统应分别显示原始制单依据和各账单的最新办理进度，并允许从账单回查批次。

### receivables-11

当批次尚未单独批准时，系统应避免提前登记应收、生成收款或向客户交付。

### receivables-13

当批量使用指定地址时，系统应排除仅用于提送货等非账单用途的地址。

### receivables-14

当逐张送审或入账时，系统应复核批次指定的往来身份、账单地址、登记资料和账期是否仍然适用。

## 验证

### receivables-4

集成测试应验证时区与筛选 [[receivables-1](#receivables-1)]、往来方与专用费用排除 [[receivables-2](#receivables-2)] 和分页分币种守恒 [[receivables-3](#receivables-3)]。

### receivables-8

系统测试应复核组单边界 [[receivables-5](#receivables-5)]、各币种与税额精度 [[receivables-6](#receivables-6)] 及并发变更和重复办理 [[receivables-7](#receivables-7)]。

### receivables-12

端到端测试应验证逐张审批 [[receivables-9](#receivables-9)]、原始依据和修订追溯 [[receivables-10](#receivables-10)] 及待审批的账务影响 [[receivables-11](#receivables-11)]。

### receivables-15

集成测试应检查指定用途 [[receivables-13](#receivables-13)] 和制单后资料变化 [[receivables-14](#receivables-14)]。
