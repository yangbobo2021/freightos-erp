<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# effectiveness: 智能建议成效分析

## 意图

把智能作业的采用、业务结果和人工评价放在同一口径下，供主管持续观察。

## 外部行为

### effectiveness-1

当主管或审计人员统计建议成效时，系统应按方案版本和选定的业务日期分别核算有明确推荐的采纳、改选、拒绝、修订和撤回，标明采纳率分母。

### effectiveness-2

当查询后续结果时，系统应只将该建议产生的有效执行结果计入报价转化、实际到达、任务完成与结算，排除尚无判断依据的样本并展示样本数。

### effectiveness-3

当评价与实际结果不符时，系统应分别保留经办反馈、最新主管结论、实际延误或未结清情况，禁止把反馈当作履约证据。

### effectiveness-5

当从作业台查看成效时，系统应允许按客户、航线、业务类型、经办人、策略与评价筛选，支持从汇总数字核对原方案、报价、任务及单票。

### effectiveness-6

当浏览、共享、保存或导出成效报表时，系统应限制为本机构主管和审计人员，并保证明细与所选口径及导出一致。

### effectiveness-8

当经办反馈引起智能方案版本更新时，系统应等待方案与成效依据当前版本一致才允许打开复盘表，避免填写中途因旧版本替换而丢失。

## 验证

### effectiveness-4

集成测试应覆盖推荐采纳分母 [[effectiveness-1](#effectiveness-1)]、后续结果去重和未知样本 [[effectiveness-2](#effectiveness-2)]、评价与履约不一致 [[effectiveness-3](#effectiveness-3)]。

### effectiveness-7

系统测试应从作业台进入并反查原始记录 [[effectiveness-5](#effectiveness-5)]，集成测试应验证跨机构、角色与导出权限 [[effectiveness-6](#effectiveness-6)]。

### effectiveness-9

系统测试应控制方案与成效到达次序，验证复盘时机和保存结果 [[effectiveness-8](#effectiveness-8)]。
