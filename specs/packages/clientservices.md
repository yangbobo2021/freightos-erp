<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# clientservices: 客户自助服务和追加费用

## 意图

让客户按权限在原单票提交需求、处理追问、决定追加报价并对实际交付验收，货代依据回执复核计费。

## 外部行为

### clientservices-1

当获授权的客户提交服务需求时，系统应校验客户和单票范围，按参考号防重并保留提出请求的真实联系人。

### clientservices-2

当双方沟通或补正时，系统应在客户侧只显示主动公开的消息、本人答复及办理进度，保留内部记录及凭据的可见边界。

### clientservices-3

当货主需要授权发生额外服务时，系统应另行核对追加服务的授权和对应单票，不能用一般查询权限确认费用。

### clientservices-5

当销售把追加方案发布到客户门户时，系统应沿用独立复核过的服务范围和售价，按联系人记录发出的版本，供客户接受、拒绝或要求调整。

### clientservices-6

当服务范围、版本、客户资料或可用期限发生改变时，系统应阻止沿用旧条件接受追加服务。

### clientservices-7

当员工提交服务结果时，系统应分开存放对客说明和内部证据，允许客户提出异议和跟踪返工。

### clientservices-8

当客户验收后，系统应在货代内部复核通过后一次性生成约定的预估收支，未验收和返工时不生成该费用。

## 验证

### clientservices-4

集成测试应验证身份和范围 [[clientservices-1](#clientservices-1)]、消息分隔 [[clientservices-2](#clientservices-2)] 及追加权限 [[clientservices-3](#clientservices-3)]。

### clientservices-9

集成测试应验证版本发布与客户答复 [[clientservices-5](#clientservices-5)]、过期与变更 [[clientservices-6](#clientservices-6)] 和返工 [[clientservices-7](#clientservices-7)]，系统测试应验证客户验收至内部复核计费 [[clientservices-8](#clientservices-8)]。
