<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# rivermoves: 驳运实绩与签收

## 意图

让内河实际交接依赖真实回执和实物核对，支持跨方式追溯。

## 外部行为

### rivermoves-1

当船舶靠泊时，系统应按挂靠序核实有效回执、船舶与泊位使用冲突以及实际先后。

### rivermoves-2

当码头逐批装卸时，系统应核对责任方、件重、船号和箱封资料，实箱需要有效的现场提送凭据。

### rivermoves-3

当转船时，系统应要求前程卸货且满足最短转驳时间，联运首程须接到前段货物。

### rivermoves-5

当调度登记离泊时，系统应核实本站全部作业、实际时间和适用的单票与监管条件。

### rivermoves-6

当货物开始运输及完成卸货时，系统应把同段所有委托的最早启运与最后到达写回分段并保护整票节点。

### rivermoves-7

当接收人领取货物时，系统应逐批记录接管依据并核对末段所需的到达和放行节点，全部交清后才允许完成。

### rivermoves-8

当签收人允许采集影像时，系统应保存授权、摘要和可下载的交接记录。

## 验证

### rivermoves-4

集成测试应验证靠泊占用与先后 [[rivermoves-1](#rivermoves-1)]、实箱和非箱交接 [[rivermoves-2](#rivermoves-2)] 及换船和前段约束 [[rivermoves-3](#rivermoves-3)]。

### rivermoves-9

集成测试应验证离泊条件 [[rivermoves-5](#rivermoves-5)]、分段与单票节点 [[rivermoves-6](#rivermoves-6)]、逐批签收 [[rivermoves-7](#rivermoves-7)] 及授权凭据 [[rivermoves-8](#rivermoves-8)]。
