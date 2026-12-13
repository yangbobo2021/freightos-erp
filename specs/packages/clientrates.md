<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# clientrates: 客户专属价与运费试算

## 意图

让客户用获准的最新专属报价条件判断运输成本和可行日期，支持后续询价。

## 外部行为

### clientrates-1

当有权人员向指定客户展示协议价时，系统应核对在用批复、客户、联系人、报价权限和展示期限，记录被授权的价表版本及对外范围。

### clientrates-2

当已展示的协议价停用、换版、过期、被收回或客户授权失效时，系统应停止该版本的对客展示，保留员工核对记录。

### clientrates-3

当客户查阅专属价时，系统应只列示业务范围、适用计量、销售分档、最低收费、对客附加费和有效期，不提供采购条款及他人配额。

### clientrates-5

当客户输入备货日、数量、重量体积和可选到达日时，系统应按生效版本试算销售明细并核对协议工作日历、班次与可用条件，不占用运力或建立正式报价。

### clientrates-6

当客户切换试算条件时，系统应清除上一组试算展示并区分预计结果与已核准报价。

## 验证

### clientrates-4

集成测试应验证授权发布 [[clientrates-1](#clientrates-1)]、撤回失效 [[clientrates-2](#clientrates-2)] 和价格范围 [[clientrates-3](#clientrates-3)]。

### clientrates-7

集成测试应验证计量和适用性 [[clientrates-5](#clientrates-5)]，系统测试应验证客户自助试算 [[clientrates-6](#clientrates-6)]。
