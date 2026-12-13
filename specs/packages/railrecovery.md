<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# railrecovery: 铁路运行中断与改配

## 意图

让承运人确认的滞留、分离和改配各自留下完整记录，车货分开后保留原委托的时间和货量边界。

## 外部行为

### railrecovery-1

当承运方通报晚点或滞留时，系统应登记当前区间、时刻、预计恢复、受影响委托和保管责任，并将货物与车皮的后续衔接风险交给相关岗位。

### railrecovery-2

在整列滞留未解除时，系统应继续接收实际到站和在站交接，阻止继续发车或终到销案，按独立核对的回执恢复。

### railrecovery-4

当在站发生误接或中途分离时，系统应按实际车号、站点、运单覆盖和整批关系核实影响范围，阻止拆散同段、重复调派和虚假到达。

### railrecovery-5

在分离货物尚未恢复时，系统应允许原班列继续办理其他交接，保留历史区间载重与货物实际保管位置，禁止提前签收或按已交接释放车辆。

### railrecovery-7

当调度查找替代班列时，系统应按原区间、承运许可、车皮适用期、后续接续与商业余量筛选，显示影响期限与同班历史表现，区分样本不足。

### railrecovery-8

当主管按承运回执确认改配时，系统应复核建议与实际现状，保存原车次、原运单、改配依据与现场责任，要求原车重办编入并按需重核出境与交接。

### railrecovery-9

当货物已在前程发出而后程仍需重办运单时，系统应只对尚未接装的后程生成新单，前程签认继续有效。

### railrecovery-11

当承运方撤回未发车的始发交接时，系统应区分卸回、车辆退编与单证撤销，保留已发生记录并限制再次执行顺序。

## 验证

### railrecovery-3

集成测试应验证通知与影响 [[railrecovery-1](#railrecovery-1)]、到站与解除界限 [[railrecovery-2](#railrecovery-2)]。

### railrecovery-6

集成测试应验证误接、跨境手续和拆分边界 [[railrecovery-4](#railrecovery-4)] 及原班列独立办理 [[railrecovery-5](#railrecovery-5)]。

### railrecovery-10

集成测试应验证候选余量及历史 [[railrecovery-7](#railrecovery-7)]、独立复核与过期撤回 [[railrecovery-8](#railrecovery-8)]、分段后补单 [[railrecovery-9](#railrecovery-9)]。

### railrecovery-12

集成测试应验证未发车退回和在途限制 [[railrecovery-11](#railrecovery-11)]。
