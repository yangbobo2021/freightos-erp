<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# railreceipts: 铁路实收与提货

## 意图

让接收人、铁路操作、客服与主管准确区分到货实绩、差异处置与最终签认，保留原有运输和点交凭证。

## 外部行为

### railreceipts-1

当铁路接收方发现短少、超量、破损或封志差异时，系统应按委托和货批核对计划与实际，保留差异、责任方、保管地点和独立决定。

### railreceipts-2

在差异尚未处理时，系统应阻止按账面正常卸交，用于卸交的实收量应与确认凭据一致，并将多到货物单独处理。

### railreceipts-4

当货物交清时，系统应记录实际到货通知、领取或接续依据和各批交付数量，按货批区分完好、破损、待提、拒收与待处置。

### railreceipts-5

当收货人拒收时，系统应保留保管责任，按凭据解除拒收或登记授权交回，并将未交付、退回、短少与签收区分开。

### railreceipts-6

当操作员登记提货签认时，系统应验证通知、授权、原始交接顺序、有效监管节点与提货余额，按岗位保护已授权签名和照片，保留可下载核对材料。

## 验证

### railreceipts-3

集成测试应验证差异录入及同人复核限制 [[railreceipts-1](#railreceipts-1)]，以及未决拦截、实收核对与余量隔离 [[railreceipts-2](#railreceipts-2)]。

### railreceipts-7

集成测试应验证通知与分批提货 [[railreceipts-4](#railreceipts-4)]、拒收恢复及结案限制 [[railreceipts-5](#railreceipts-5)]，以及凭据边界与运输节点 [[railreceipts-6](#railreceipts-6)]。
