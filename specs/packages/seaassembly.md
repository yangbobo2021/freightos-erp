<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# seaassembly: 从委托生成海运预配

## 意图

让经办人从已有委托选择可履行的装运组合，一次保存集运与海运预配。

## 外部行为

### seaassembly-1

当操作员从未关联集运的水路委托发起预配时，系统应沿用货物和起讫方向，对指定的船期及实际装载上限核对整箱、拼箱或非箱货。

### seaassembly-2

当核对多张指定单票时，系统应阻止重复、不同航线或货类、直单并票、配额冲突及超过可用舱位的预配。

### seaassembly-3

当经办人选择查找其他可拼单票时，系统应在指定各票不变的前提下按交期、空间和票数推荐可选的同线组合，同时保留只用指定票的方案。

### seaassembly-5

当选择的单票有备货、承运人或交期偏差时，系统应指出涉及的票号和依据，在保存前要求独立的例外说明。

### seaassembly-6

当用户确认预配时，系统应重新检查单票、货物、报价和配额依据是否仍适用，在同一事务创建集运、订舱草稿与单票关联记录，保留原始委托参考。

### seaassembly-7

当保存工作草稿时，系统应保留实际承运申请、回执、单证和信用核对的后续步骤，不得自动登记承运确认。

## 验证

### seaassembly-4

系统测试应验证单票入口与不同服务 [[seaassembly-1](#seaassembly-1)]、舱位和委托约束 [[seaassembly-2](#seaassembly-2)] 和保留指定票的备选组合 [[seaassembly-3](#seaassembly-3)]。

### seaassembly-8

集成测试应验证异常说明 [[seaassembly-5](#seaassembly-5)]、并发变更及原子保存 [[seaassembly-6](#seaassembly-6)] 和业务草稿与承运承诺的区分 [[seaassembly-7](#seaassembly-7)]。
