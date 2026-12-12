<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# allotments: 承运合同与协议配额

## 意图

让商业承诺受客户授权、工作日历、可兑现运力和落地费用共同约束。

## 外部行为

### allotments-1

当各站维护作业安排时，系统应保存所在地、时区、工作星期和节假日或补班例外，保留调整依据。

### allotments-2

当商务登记承运协议时，系统应核对运输方式、方向、期间、计量单位、供应总量及逐段服务范围。

### allotments-3

当计算线路时，系统应考虑备货日、作业日历、周班、交接和末端工作日，既能推算最早送达，也能从目标时间倒排备妥日。

### allotments-5

当商务指定客户协议时，系统应隔离客户使用资格，维护保留额度和最高用量，阻止挤占其他客户保留的余额。

### allotments-6

当价格负责人更新协议时，系统应保留版本、分档、最低收费和附加费，只有独立审批后才提供新版本，且不得从公开价表修改协议价。

### allotments-7

当人员申请报价时，系统应同时核对业务方向、货物、客户、时效、价格版本、承运配额和客户余额，按各币种展示对比依据。

### allotments-9

当获批报价成交或已有单票申请合同配额时，系统应按实际计量重新核对并在同一事务中登记占用和依据。

### allotments-10

当关联单票改变配载或实际启运时，系统应阻止超量与错配并保存实际使用，取消可退单票时应释放余额。

### allotments-11

当多人并行使用最后一份配额时，系统应仅允许其中一次消耗并保留其他原始报价。

## 验证

### allotments-4

单元测试应复核日历例外 [[allotments-1](#allotments-1)]、计量与合同区间 [[allotments-2](#allotments-2)] 及跨周、停班、转运和逆向时限 [[allotments-3](#allotments-3)]。

### allotments-8

集成测试应覆盖客户保护量 [[allotments-5](#allotments-5)]、价表版本与入口限制 [[allotments-6](#allotments-6)] 以及智能作业台的资格、费用及交期判断 [[allotments-7](#allotments-7)]。

### allotments-12

集成测试应复核成交占用 [[allotments-9](#allotments-9)]、装载、取消、退额 [[allotments-10](#allotments-10)]，PostgreSQL 并发测试应验证最后一份额度不会超卖 [[allotments-11](#allotments-11)]。
