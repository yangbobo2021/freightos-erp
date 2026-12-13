<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# clientbooking: 客户订舱委托

## 意图

让货主直接提交运输请求，货代先复核再建单，所有正式运力操作仍由对应业务办理。

## 外部行为

### clientbooking-1

当整户订舱联系人整理运输委托时，系统应支持从原文提取可更正的运输和货物资料，提交前核对运输方式、方向、地点、装载单元、货物件重体积及日期。

### clientbooking-2

当客户沿用已接受的门户报价时，系统应核对该联系人的报价权限、出具版本、有效条件及委托一致性，阻止变更报价条件或重复申请。

### clientbooking-3

当客户正式提交时，系统应保留客户参考号、原文和核实值，产生货代待办，不自动转单、占舱或产生费用。

### clientbooking-5

当员工要求补正或拒绝委托时，系统应把回复记入相应版本，补正后按新版重审，客户也可在受理前撤回。

### clientbooking-6

当货代确认受理时，系统应核对最新授权与业务条件，按操作或销售权限分别创建直接委托单票或办理对应报价成交，保持一份委托只对应一票。

### clientbooking-7

当员工或客户回查委托时，系统应分开提供内部办理依据与对客回执，区分货代受理与实际订舱结果，并按查货授权进入对应单票。

## 验证

### clientbooking-4

集成测试应验证订舱资料 [[clientbooking-1](#clientbooking-1)]、报价关联约束 [[clientbooking-2](#clientbooking-2)] 及待办和参考号 [[clientbooking-3](#clientbooking-3)]。

### clientbooking-8

集成测试应验证委托版本和回复 [[clientbooking-5](#clientbooking-5)] 及受理转单 [[clientbooking-6](#clientbooking-6)]，系统测试应验证双端核对及单票回查 [[clientbooking-7](#clientbooking-7)]。
