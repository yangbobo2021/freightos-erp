<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# riverchanges: 晚靠与改泊

## 意图

在船期发生变化时只重排受影响的时段，保留既有实绩与航次关系。

## 外部行为

### riverchanges-1

当调度提出晚靠或改泊时，系统应保留已离泊站次和原始航序，在船组与码头窗口允许时比较后续作业时间。

### riverchanges-2

当已靠泊作业延长时，系统应保留实际靠泊和原泊位，阻止侵占另一个已占用窗口。

### riverchanges-3

当系统预览变化时，应指出受影响的委托、时效与预报。

### riverchanges-5

当主管核准变更时，系统应要求独立复核，重新核对占用和外部回执并保存变更前后凭据。

### riverchanges-6

当改约影响现有承运衔接时，系统应重新计算委托时间并跟进可能误接或超期的业务。

## 验证

### riverchanges-4

集成测试应验证晚靠后的剩余排程 [[riverchanges-1](#riverchanges-1)]、作业延长 [[riverchanges-2](#riverchanges-2)] 及影响预览 [[riverchanges-3](#riverchanges-3)]。

### riverchanges-7

集成测试应验证确认前复查与原始记录 [[riverchanges-5](#riverchanges-5)]，以及受影响业务的跟进 [[riverchanges-6](#riverchanges-6)]。
