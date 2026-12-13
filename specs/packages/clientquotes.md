<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# clientquotes: 门户报价与回执

## 意图

将审批后的精确报价交到指定采购联系人，客户直接回复，货代继续核对承诺和成交。

## 外部行为

### clientquotes-1

当销售选择向门户出具时，系统应核对客户、联系人、原询价归属、权限、有效期、价格和运力条件，按经核对的对外摘要一次性发布。

### clientquotes-2

当客户回查报价时，系统应提供已出具的运输条件、计价明细和各币种合计，可校验并下载原版；禁止读取内部成本与其他接收人的版本。

### clientquotes-3

当销售收回报价查阅或授权不再有效时，系统应停止访问并保留已出具的原始版本和回执。

### clientquotes-5

当客户对门户报价做出收悉、接受、要求更改或拒绝的答复时，系统应核对原版本及最新状态，记录联系人与答复依据，承接销售跟进或改报，并将接受与转单分开。

### clientquotes-6

当询价变更、报价过期、协议或时效条件不再成立时，系统应禁止按旧版接受，告知需重新核价。

### clientquotes-7

当员工和客户分别打开对应记录时，系统应能沿原始询价找到可见报价，并在各自权限内核对办理结果。

## 验证

### clientquotes-4

集成测试应验证出具条件 [[clientquotes-1](#clientquotes-1)]、价格版本范围 [[clientquotes-2](#clientquotes-2)] 和收回访问 [[clientquotes-3](#clientquotes-3)]。

### clientquotes-8

集成测试应验证回复入账 [[clientquotes-5](#clientquotes-5)] 及失效拦截 [[clientquotes-6](#clientquotes-6)]，系统测试应验证员工和客户双端核对 [[clientquotes-7](#clientquotes-7)]。
