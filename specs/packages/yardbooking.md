<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# yardbooking: 场站联动预约

## 意图

在车辆抵达前一并安排出入闸、过磅和服务位置，从同一个日历管理冲突、改变和取消。

## 外部行为

### yardbooking-1

当调度登记来车时，系统应核对经营范围、委托、箱型、货类、车辆与司机标识，并按公路运输和预约窗口约束现场作业。

### yardbooking-2

当调度比较时段时，系统应按场所营业时段、局部停用、车辆及司机冲突和各位置能力求解可衔接的入场、过磅、服务和离场时段。

### yardbooking-3

当历史样本足够时，系统应在稳妥排程中用本场站同类已完成服务时长调整预留，显示所用样本数与依据。

### yardbooking-5

当调度确认或更改预约时，系统应重算全部约束、拒绝旧候选，原子释放被替代的预约并保留历史。

### yardbooking-6

当临时停用、场所关闭或恢复影响已确认时段时，系统应标明受影响预约并同步待办。

### yardbooking-7

当调度撤销预约或核实车辆未到时，系统应核实时间和实际进展，释放占用并保留依据。

## 验证

### yardbooking-4

集成测试应覆盖来源与范围 [[yardbooking-1](#yardbooking-1)]、逐段排程与跨场冲突 [[yardbooking-2](#yardbooking-2)] 及历史时长 [[yardbooking-3](#yardbooking-3)]。

### yardbooking-8

系统测试应验证并发占用与改约 [[yardbooking-5](#yardbooking-5)]、受影响时段和任务 [[yardbooking-6](#yardbooking-6)] 以及取消和未到记录 [[yardbooking-7](#yardbooking-7)]。
