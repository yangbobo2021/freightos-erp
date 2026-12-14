<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# arrivalterms: 单票到达要求与原始依据

## 意图

货代从客户要求核对预计到达，未报价的单票和客户门户委托也保留时限。

## 外部行为

### arrivalterms-1

当客户直接委托或按报价委托并经受理时，系统应保存获受理版本的到达期限，既有正式受理也能回查。

### arrivalterms-2

当经办人员在到达前补录、更正或撤回单票补充要求时，系统应核对当前版本、岗位、日期和依据并保留变更前后的日期及操作人。

### arrivalterms-3

当人员查阅单票时，系统应让获准岗位查明生效日期和来源，区分报价、委托、单独约定与发运期限，不允许用普通编辑覆盖原始要求。

### arrivalterms-5

当同票有多项仍生效的到达要求时，系统应按其中最早一天核对时效，在配载、改期、改配、工作台和单票智能分析中采用相同口径，保留原报价条件。

### arrivalterms-6

当未使用采购发运业务时，系统应独立完成期限核对，有过采购发运业务的机构停用后仍应核对未解除的合同义务。

## 验证

### arrivalterms-4

集成测试应校验新旧客户受理 [[arrivalterms-1](#arrivalterms-1)] 和期限改动限制 [[arrivalterms-2](#arrivalterms-2)]，系统测试应覆盖双语来源核对 [[arrivalterms-3](#arrivalterms-3)]。

### arrivalterms-7

集成测试应核对多来源取值及旧建议失效 [[arrivalterms-5](#arrivalterms-5)]，并覆盖从未启用、正常办理与停用后的核对 [[arrivalterms-6](#arrivalterms-6)]。
