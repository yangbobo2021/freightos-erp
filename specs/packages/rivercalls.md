<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# rivercalls: 驳运时窗与航次排程

## 意图

用可追溯的船组、码头资源与受理回执安排挂靠。

## 外部行为

### rivercalls-1

当调度登记作业窗口时，系统应按同一码头与泊位排除重叠时段并保存换场和吞吐依据。

### rivercalls-2

当另一位主管确认窗口时，系统应允许使用有效窗口并在暂停期间停止新分配，已占用的窗口应保留待处理关系。

### rivercalls-4

当调度提出挂靠计划时，系统应基于承运方给定的区间时间、码头吞吐、可用窗口和每艘船的占用比较挂靠次序。

### rivercalls-5

当调度核对推荐时，系统应列出当地作业时间、等待和允许的缓冲，说明条件不满足和截断搜索的情况。

### rivercalls-6

当调度确认方案时，系统应按原始条件重算并拒绝已失效或属于其他公司或账号的方案。

### rivercalls-8

当调度将预约送交后，系统应按挂靠逐项核实外部回执，全部接受后才能向配载开放。

### rivercalls-9

当任一预约被拒绝或调度撤约时，系统应等待其余预约的撤销依据后才释放航次资源。

### rivercalls-10

当调度在释放后改约时，系统应保留旧版本与各次处理依据。

## 验证

### rivercalls-3

集成测试应验证泊位时段边界 [[rivercalls-1](#rivercalls-1)] 和复核、暂停与恢复 [[rivercalls-2](#rivercalls-2)]。

### rivercalls-7

集成测试应验证可行次序与跨合同占用 [[rivercalls-4](#rivercalls-4)]、等待与时间约束 [[rivercalls-5](#rivercalls-5)] 和过期预览 [[rivercalls-6](#rivercalls-6)]。

### rivercalls-11

集成测试应验证逐项确认 [[rivercalls-8](#rivercalls-8)]、拒绝与撤约 [[rivercalls-9](#rivercalls-9)] 和重排保留旧版本 [[rivercalls-10](#rivercalls-10)]。
