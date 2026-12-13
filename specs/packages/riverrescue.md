<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# riverrescue: 驳运甩载与改配

## 意图

在甩载或误接后恢复尚未执行的航段，保留货物保管链和原始安排。

## 外部行为

### riverrescue-1

当调度上报甩载或误接时，系统应定位尚未执行的首程、实际保管点和已交清前段，在船或部分接装的货物不得整单重排。

### riverrescue-2

当主管核实承运撤回时，系统应核对原提送预报的解除状态后只释放未执行的剩余站次，同时生成待改配任务。

### riverrescue-4

当调度比较接续方案时，系统应从实际交接码头和核准的新时限出发避开失败航次。

### riverrescue-5

当调度确认恢复时，系统应重新核实空位、承运方和到达时间，关联旧方案及新确认凭据并保留原始实绩。

### riverrescue-7

当现有可选航次均无法满足时限时，另一位有权人员应可凭新的委托指示延期，保留原期和每次延期并使旧方案失效。

## 验证

### riverrescue-3

集成测试应验证事故定位和在船拦截 [[riverrescue-1](#riverrescue-1)] 以及待撤回预报和余量释放 [[riverrescue-2](#riverrescue-2)]。

### riverrescue-6

集成测试应验证误接后选线 [[riverrescue-4](#riverrescue-4)] 及重新核实和完整保管链 [[riverrescue-5](#riverrescue-5)]，覆盖延期重算 [[riverrescue-7](#riverrescue-7)]。
