<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# airservice: 空运分批时效与承诺

## 意图

以每票的有效订舱为准，在预报、客户跟踪、现场和分析之间使用一致的日期依据。

## 外部行为

### airservice-1

当空运分单已全量确认时，系统应按有效航段、工作空间时区及分批中最晚的首程起飞和末程到达确定整票计划。

### airservice-2

当正式航空档案仍有未确认货量、改期未核对或停航时，系统不得用原集运日期推断整票能够按时到达。

### airservice-3

当经办人查阅空运单票时，系统应分别显示各批订舱、航段、待确认件数、受影响的变更与原集运计划。

### airservice-5

当有要求到达日期的分单按计划会晚到或逾期未登记到达时，工作台应给出依据并指向经办业务。

### airservice-6

当统计计划日期或供智能比价使用的历史到达表现时，系统应按整票计划和全程实际节点取值，不把未确认计划计为已有样本。

### airservice-7

当比较原计划与当前计划时，系统应保留原主单日期并区分未确认计划和未关联集运。

## 验证

### airservice-4

集成测试应覆盖拆批、时区及改配 [[airservice-1](#airservice-1)]、欠额和待复核 [[airservice-2](#airservice-2)]，系统测试应核对从单票到订舱的回查 [[airservice-3](#airservice-3)]。

### airservice-8

集成测试应核对时限提醒 [[airservice-5](#airservice-5)]、查询区间和到达样本 [[airservice-6](#airservice-6)]、原日期留存和改期前后口径 [[airservice-7](#airservice-7)]。
