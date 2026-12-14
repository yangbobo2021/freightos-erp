<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# servicereview: 从运营分析确认逐票跟进

## 意图

操作和客服从当前报表中找出仍需核实的业务，检查风险与已有任务，按单票确认内部跟进并回查依据。

## 外部行为

### servicereview-1

当有经办权限的人员从准点与停留或货量分析选择跟进时，系统应重新核对当前机构、岗位、指标、期间、日期口径、筛选、分组及时间下钻，按选中明细的完整范围计算候选。

### servicereview-2

当系统分析已过计划尚无凭证、确认未完成、到达待签收或货物资料缺报时，系统应按实际进度区分可跟进、已有任务、只需核对或已结束，显示原始业务、日期和判断依据。

### servicereview-3

当列出具体行动时，系统应优先提示受影响的前置环节，显示责任人、时限、可追溯的班次样本和原有任务，不应把少一个时间凭据写成已确认延误。

### servicereview-5

当经办人尚在核对候选时，系统不得自动建立方案、任务、收付款或发送信息。

### servicereview-6

当经办人明确选择一票或多票确认时，系统应重算所见范围和每票依据，仅为选中的可办异常建立可追溯的单票建议及对应的内部任务，登记处理人、核对说明和报表来源。

### servicereview-7

当机构、岗位、日期、数据、任务或所选行动变化时，系统应阻止用旧依据确认，同批任一行动失败时不应留下其他已执行行动，重试相同确认不得多建任务。

### servicereview-9

当人员核查已确认的行动时，系统应允许回看原指标和判断依据，打开对应方案、任务及单票，按实际业务和任务凭据重新核对。

### servicereview-10

当经办人在手机或桌面浏览器中使用中文或英文工作时，系统应保留原选区并明确展示已选和实际交办的单票，刷新后按当前数据区分已办或待跟进。

### servicereview-12

当委托未装运并缺少件数、毛重或体积时，系统应允许经办核实缺少的货量，仍允许保留待查资料，分别呈现已安排、曾跟进未解决和新发现的事项。

### servicereview-13

当上次任务已办但实际到货凭据仍未补录时，系统应保留异常，允许经办打开上次同类跟进并在核实后再次安排，排除已撤回的跟进。

### servicereview-15

当单票已登记零体积或零毛重时，系统应按已填值核对当前报表。装运前需要核实零毛重时，跟进依据应区别该零值与缺报字段。

## 验证

### servicereview-4

集成测试应核对范围和跨页结果 [[servicereview-1](#servicereview-1)]、业务事实与状态 [[servicereview-2](#servicereview-2)]、行动选择及已有任务 [[servicereview-3](#servicereview-3)]。

### servicereview-8

集成测试应核对只读研判 [[servicereview-5](#servicereview-5)]、逐票执行 [[servicereview-6](#servicereview-6)] 及变化、重复与失败回滚 [[servicereview-7](#servicereview-7)]。

### servicereview-11

系统测试应核对来源、反馈和执行去向 [[servicereview-9](#servicereview-9)] 以及按设备及语言复查 [[servicereview-10](#servicereview-10)]。

### servicereview-14

集成测试应核对只缺体积也能派发以及补齐后消除缺项 [[servicereview-12](#servicereview-12)]，核对同类任务完成、实际到货和撤回后的区别 [[servicereview-13](#servicereview-13)]。

### servicereview-16

集成测试应核对缺报指标和零值时单票的实际待办依据 [[servicereview-15](#servicereview-15)]。
