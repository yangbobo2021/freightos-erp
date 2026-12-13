<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# seacollection: 提离与受监管转场

## 意图

使货代按实物交接性质核对放行和提货条件，防止把转场当作交付。

## 外部行为

### seacollection-1

当用户核对已卸船单元时，系统应按关联单票列出到港、目的地放行、主分单指令和是否需要内部复核，链接到业务凭据且不披露信用数据。

### seacollection-2

当经办人登记普通提离时，系统应逐票复核到港、方向适用的放行节点、承运人放货指令、已启用的监管条件和客户信用限制。

### seacollection-3

当按整箱提离时，系统应检查实际提离时间是否在对应主单及适用分单的放货期内，并在已提离后禁止撤回该次实际交接所用的指令。

### seacollection-5

当主管登记受监管转场时，系统应要求已取得的外部授权及其时间、接收场所、保管方和出场凭据，逐票核对到达、承运人指令、监管及信用限制，保留后续到场待办。

### seacollection-6

当用户确认受监管转场到达时，系统应核对同一接收场所、保管方、实际时刻和接收凭据，只关闭相应转场待办。

### seacollection-7

如果转场到达尚未核实，则系统应阻止点收和签收，转场接收不应自动完成清关、放货、点收或客户签收。

## 验证

### seacollection-4

集成测试应验证不同岗位的核对资料 [[seacollection-1](#seacollection-1)]、清关或信用受限时的拦截 [[seacollection-2](#seacollection-2)] 和主分单时限、撤回限制 [[seacollection-3](#seacollection-3)]。

### seacollection-8

系统测试应核对受监管转场的权限与依据 [[seacollection-5](#seacollection-5)]、到场核验 [[seacollection-6](#seacollection-6)]、转场与实际交付的区分 [[seacollection-7](#seacollection-7)]。
