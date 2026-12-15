<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# carriermetrics: 承运商履约与成本分析

## 意图

让运营和财务从同一票委托分开核查承运履约与金额变化。

## 外部行为

### carriermetrics-1

当人员按取货、交付或委托日期核查承运人时，系统应逐项统计委托、涉及单票、拒绝、异常、部分签收、超期及已完成交接的准时率。

### carriermetrics-2

当人员变更预计交付时间时，报表应按最初约定判断是否准时，交接未完成时不计入准时率。

### carriermetrics-4

当经营授权岗位复核关联成本时，系统应在同一货币口径下分别统计核定、关联时、供应商实际、差额、未付与冲销，并允许追查原委托及费用。

### carriermetrics-5

当其他岗位查看履约时，系统应隔离金额报表及核价依据。

### carriermetrics-7

当核对承运履约时，系统应逐委托分别统计签收凭单、签收来件对应的凭单和明确实收件数，并在签收记录中仅向有权查阅来件的岗位提供原件入口。

## 验证

### carriermetrics-3

集成测试应验证分组、时段和原始记录 [[carriermetrics-1](#carriermetrics-1)]，核对估时变更、分批签收与准时分母 [[carriermetrics-2](#carriermetrics-2)]。

### carriermetrics-6

集成测试应验证账单前后及冲销的金额口径 [[carriermetrics-4](#carriermetrics-4)] 和岗位可见性 [[carriermetrics-5](#carriermetrics-5)]。

### carriermetrics-8

集成测试应区分手工及来件签收、取货及末端，核实分批汇总和不同岗位的原件入口 [[carriermetrics-7](#carriermetrics-7)]。
