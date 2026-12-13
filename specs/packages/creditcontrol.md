<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# creditcontrol: 客户授信与单票例外

## 意图

让财务与操作在新增运输承诺之前核对客户信用条件和已确认例外。

## 外部行为

### creditcontrol-1

当财务团队设置或修订客户授信时，系统应按委托客户及币种记录额度、逾期宽限天数、是否含未开单预估、到期日和依据。

### creditcontrol-2

当财务调整、暂停或停用控制时，系统应要求另一名有权成员批准，保留旧版本和未通过的申请，且只执行最新生效的规则。

### creditcontrol-3

当核算占用时，系统应以受托客户和单票的稳定标识归集有效应收，扣除实际核销和已确认冲减，列出逾期、未开立及已占用金额，并防止把未核销的预收直接冲减欠款。

### creditcontrol-5

在已启用授信控制的客户申请订舱或办理交付前检查时，系统应按当前业务日检查超额、逾期、过期、暂停和未覆盖币种，保持未配置客户的原有业务路径。

### creditcontrol-6

当一票业务需临时例外时，系统应仅接受针对被限制的单票和控制环节的有期申请，独立复核且不放宽其他单票或币种。

### creditcontrol-7

当占用、逾期金额或单票应收超过批准时，或原规则、例外期限发生变化时，系统应拒绝沿用过时的临时批复。

### creditcontrol-8

当操作人员查验是否允许继续时，系统应指出受限环节和应联系的岗位，仅向财务和授权商业岗位显示具体授信与金额。

## 验证

### creditcontrol-4

集成测试应覆盖申请与期限 [[creditcontrol-1](#creditcontrol-1)]、独立审批与原版本 [[creditcontrol-2](#creditcontrol-2)]、客户改名、部分核销、预估、逾期和预收 [[creditcontrol-3](#creditcontrol-3)]。

### creditcontrol-9

系统测试应验证空运、海运及单票前置检查 [[creditcontrol-5](#creditcontrol-5)]、限票审批 [[creditcontrol-6](#creditcontrol-6)]、失效批复 [[creditcontrol-7](#creditcontrol-7)]、岗位与公司隔离 [[creditcontrol-8](#creditcontrol-8)]。
