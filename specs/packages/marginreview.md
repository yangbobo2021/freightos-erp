<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# marginreview: 从成交报价核对单票毛利变化

## 意图

让经办人员用本票原始报价和账单解释毛利变化，核对主要来源，交办后用最新凭据复查。

## 外部行为

### marginreview-1

当有商务权限的成员核查单票毛利时，系统应在每种原币内按应收或应付及费用名称归集成交报价和有效费用，列出当前计入业务毛利的每一笔及对应账单或报价依据。

### marginreview-2

当解释成交毛利与预计业务毛利之间的差额时，系统应按收入正向及成本反向分解报价至计费基数、开立差异、后续更正和有效税额的影响，各项之和可与同口径运营报表核对。

### marginreview-3

当账单尚待审核或费用缺少开立前快照时，系统应采用当前费用金额并说明依据，不得从草稿、同名费用或其他单票推断原始金额。

### marginreview-4

当没有本币成交报价时，系统应说明缺少可比较报价并保留本币费用构成，代收代付和作废金额不得计入业务毛利。

### marginreview-6

当商务人员以中英文追问本票毛利变化时，系统应按原币提示有依据的主要增减项及来源，避免将费用名称相同当作同一业务事实。

### marginreview-7

当有经办权限的商务人员从毛利结果发起复核时，系统应保留所选币种的来源和差额，优先提示毛利低于成交报价或预计亏损的情况，在批准前不改变业务。

### marginreview-8

当人员确认交办时，系统应重新核对本票依据，仅允许有相应权限者生成一项内部核对任务，阻止旧建议或重复任务并保留审批依据。

### marginreview-9

当人员复查任务效果时，系统应按原始币种显示最新依据和差额，区分任务完成、异常解除及当前无可比数据。

### marginreview-10

当无商务权限的成员查看单票或任务时，系统不得通过建议、任务、问答或复盘披露原报价或账款金额。

### marginreview-12

当用户在手机或桌面浏览器核查单票时，系统应允许按原币查看各项影响、核对对应费用和业务凭据、交办及回查最新结果。

## 验证

### marginreview-5

集成测试应按独立算例核对范围与来源 [[marginreview-1](#marginreview-1)]、分解及回算 [[marginreview-2](#marginreview-2)]、草稿与未留快照 [[marginreview-3](#marginreview-3)] 及缺失报价和排除项 [[marginreview-4](#marginreview-4)]。

### marginreview-11

集成测试应核对业务问答 [[marginreview-6](#marginreview-6)]、行动及依据 [[marginreview-7](#marginreview-7)]、变化和权限 [[marginreview-8](#marginreview-8)]、结果回查 [[marginreview-9](#marginreview-9)] 以及非商务岗位隔离 [[marginreview-10](#marginreview-10)]。

### marginreview-13

系统测试应核对从单票到交办和复查的双语路径 [[marginreview-12](#marginreview-12)]。
