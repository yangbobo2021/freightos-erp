<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# carriercost: 承运比价与应付核对

## 意图

让团队在交单前按有依据的服务与风险选价，向供应商结算时查清原来已计入哪一笔成本。

## 外部行为

### carriercost-1

当商务岗位比较同一笔委托的承运报价时，系统应核对报价依据、服务时限、货币精度和适用日期，并仅使用有效的预算汇率跨币比较。

### carriercost-2

当人员选择费用、时效或可靠性优先时，系统应按该目标和承诺时限列出方案，并显示本公司已完成的同类委托样本、履约表现与缺少样本的情况。

### carriercost-3

当人员选定报价送审时，系统应复核提议依据和记录版本，并保留原始候选、排序与选择说明。

### carriercost-5

当报价待复核时，系统应要求另一位财务或负责人决定是否采纳，阻止未复核交单和变更已约定的承运人。

### carriercost-6

当财务确认承运人已接受的有效报价时，系统应提供本票同一供应商及币种的费用供匹配，允许关联已有应付或登记新增预估，阻止重复计入。

### carriercost-7

当账单更新、费用撤销或报价撤回时，系统应保留选价、入账和原费用的关联，保护制单、预提及已结算的事实。

### carriercost-8

当核价与结算处理未完时，系统应跟进审批及入账任务，限制价格明细和决定只向获准的岗位开放。

## 验证

### carriercost-4

集成测试应验证换算与日期 [[carriercost-1](#carriercost-1)]、履约样本与排序 [[carriercost-2](#carriercost-2)]、过期或变化提议的复核 [[carriercost-3](#carriercost-3)]。

### carriercost-9

集成测试应验证独立复核 [[carriercost-5](#carriercost-5)]、费用归并 [[carriercost-6](#carriercost-6)]、追溯与撤销 [[carriercost-7](#carriercost-7)] 及岗位限制 [[carriercost-8](#carriercost-8)]，系统测试应从委托进入比选和独立复核。
