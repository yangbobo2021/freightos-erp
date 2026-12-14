<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# flightrecovery: 联合改配

## 意图

航班改期或停航后，让操作和调度共同安排多笔受影响订舱，避免把同一份余舱分给多批货。

## 外部行为

### flightrecovery-1

当航班发生变更时，系统应只列出本机构本班次仍需核对的实际订舱，保留已飞航段并说明代理、货站和货差等需要原处办理的原因。

### flightrecovery-2

当计算替代路径时，系统应同时核实未飞航段、实到和交接时刻、备货、最低衔接时间、承运截止、时间窗和已经承诺的交期。

### flightrecovery-3

当多笔订舱竞争舱位时，系统应联合核对每一航段的可用件数、重量和体积，允许本票沿用已占舱位，不得预支其他订舱尚未释放的舱位。

### flightrecovery-5

当提出安排时，系统应说明优先顺序、候选范围、已占和新增用量、冲突与余舱，不得把搜索受限或超时说成没有可用航班。

### flightrecovery-6

当确认一个或多个安排时，系统应要求逐笔核实依据，对交期风险作明确确认，核对经办人、版本、时刻和容量变化，全部所选安排须同时成功或全部不写入。

### flightrecovery-7

当处理成功时，系统应复用原订舱的航段替换及核对流程，保存原航段和实际凭据，追踪仍需确认的记录、跟进任务以及经办人，不得代为发信或替承运人答复。

### flightrecovery-9

当从承运通知或航空作业办理时，系统应让有权成员比较协调方案、选择待处理的订舱并回查历史，每笔已处理订舱均可返回原业务。

## 验证

### flightrecovery-4

系统测试应验证候选资格与隔离 [[flightrecovery-1](#flightrecovery-1)]、路径和交期约束 [[flightrecovery-2](#flightrecovery-2)]、三种容量的联合分配和分批确认 [[flightrecovery-3](#flightrecovery-3)]。

### flightrecovery-8

集成测试应验证最优解与受限提示 [[flightrecovery-5](#flightrecovery-5)]、版本和事务 [[flightrecovery-6](#flightrecovery-6)]、办理后追踪和剩余任务 [[flightrecovery-7](#flightrecovery-7)]。

### flightrecovery-10

浏览器测试应验证联合改配和回查路径 [[flightrecovery-9](#flightrecovery-9)]。
