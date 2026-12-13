<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# riverloads: 内河逐段配载与转驳

## 意图

基于可用航次与既有配载为委托选择可解释的内河接驳。

## 外部行为

### riverloads-1

当调度比较可行路线时，系统应从已受理航次按承运人、委托时间、码头衔接和转驳上限匹配直达或换船路径。

### riverloads-2

当调度优先考虑可靠性时，系统应依据同承运人同卸点已完成记录估计迟延并标明样本与余量。

### riverloads-3

当无法安排或搜索被截断时，系统应说明限制且不得预留。

### riverloads-5

当系统分配货批时，应对每个装卸点和途经区间核对可用装卸量、合同限额及逐船货类、重量、非箱容积、箱位与插座。

### riverloads-6

当调度确认配载时，系统应重核全部依据并原子预留，未解除的配载应保护关联预约。

### riverloads-7

当调度在实绩前撤回配载时，系统应保留历史并释放对应区间和装卸容量。

## 验证

### riverloads-4

集成测试应验证换船衔接 [[riverloads-1](#riverloads-1)]、历史迟延与样本 [[riverloads-2](#riverloads-2)] 及受限原因 [[riverloads-3](#riverloads-3)]。

### riverloads-8

集成测试应验证逐段能力复用与拒载 [[riverloads-5](#riverloads-5)]、重新核实及关联保护 [[riverloads-6](#riverloads-6)] 和释放 [[riverloads-7](#riverloads-7)]。
