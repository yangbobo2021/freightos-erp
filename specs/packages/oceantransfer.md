<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# oceantransfer: 跨机构海运预报

## 意图

将已确认订舱与已装妥的逐票逐箱货量传给目的港，在当地重新核验。

## 外部行为

### oceantransfer-1

当经办人共享海运主单与收发货人时，系统应仅从未发生待核差异的已确认订舱中，按整份主单、实箱或批次和逐票实装货量生成完整预报，排除船东回执原文和内部凭据。

### oceantransfer-2

当接收方选择按海运预报建档时，系统应以本地客户和单票生成核对清单，检查整箱独占、拼箱共载、分箱合计、批次归属、箱封冲突及原单重复。

### oceantransfer-3

当非集装箱货物按重量计量时，系统应接受明确记录的零体积，整箱及拼箱仍须逐行填写正体积。

### oceantransfer-5

当收方按核对结果接收时，系统应保存代理预报、主分单关联和当地映射清单并区分原发件内容，保留单票或整批回滚，不生成本地订舱、核重或进场、放行与装船事件。

### oceantransfer-7

当同一箱多份分单由出口端交给进口代理时，两端应独立核实交接、单证、放货和费用，同一机构的港区停留分析按一个实箱累计。

## 验证

### oceantransfer-4

集成测试应覆盖完整预报条件 [[oceantransfer-1](#oceantransfer-1)]、分箱合计与冲突 [[oceantransfer-2](#oceantransfer-2)]、非箱货零体积和箱货限制 [[oceantransfer-3](#oceantransfer-3)]。

### oceantransfer-6

系统测试应验证本地映射、回滚与实物边界 [[oceantransfer-5](#oceantransfer-5)]。

### oceantransfer-8

集成测试应从整箱内两份拼箱分单的出口交接复核至进口端清关、点收、还箱、收费与结案 [[oceantransfer-7](#oceantransfer-7)]。
