<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# riverorders: 内河委托与分批

## 意图

把订舱委托与实际货源、分段和设备唯一关联。

## 外部行为

### riverorders-1

当操作发起货运委托时，系统应匹配全程内河或指定的水运分段，并核实起止、时限、关联经营方和可办范围。

### riverorders-2

当经办人登记分批时，系统应按同段有效分配逐货项核对件数、重量、体积及整箱数量。

### riverorders-3

当操作使用单票整箱时，系统应核对箱号、封志、箱重与其他专业作业的有效记录。

### riverorders-4

当调度发起空箱调拨时，系统应保留委托人、箱东、箱型和自重并防止同一箱号再分配给其他作业。

### riverorders-6

当委托送交、接受、拒绝或申请撤销时，系统应保留回复及原始分批依据并按最终结果决定释放。

### riverorders-7

当单票推进时，系统应阻止未经确认或配载、未覆盖全量以及未交清的关联操作跳过内河作业。

### riverorders-8

在有效委托期间，系统应阻止从单票、货物、箱柜及其他作业入口改写关联事实。

## 验证

### riverorders-5

集成测试应验证分段与整票 [[riverorders-1](#riverorders-1)]、跨委托分批 [[riverorders-2](#riverorders-2)]、实箱约束 [[riverorders-3](#riverorders-3)] 及空箱占用 [[riverorders-4](#riverorders-4)]。

### riverorders-9

集成测试应验证申请和撤销历史 [[riverorders-6](#riverorders-6)]、单票进度 [[riverorders-7](#riverorders-7)] 及关联保护 [[riverorders-8](#riverorders-8)]。
