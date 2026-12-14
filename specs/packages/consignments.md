<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# consignments: 特殊货物资料与交单

## 意图

让货代逐票比对经授权的危险货物资料与托运人提供的凭据，将核对底稿、签发结果和交单责任衔接起来。

## 外部行为

### consignments-1

当关务或主管导入有权使用的资料时，系统应按公司、运输方式、适用地区和版本核实来源、许可、有效期间及文件摘要。

### consignments-2

当另一位主管核准一版资料时，系统应按适用范围保留唯一在用版本、原始记录和复核证据，阻止倒退、过期和已撤回版本继续使用。

### consignments-3

当授权岗位复查来源时，系统应允许按条目编号查看适用记录与版本间变化，限制原始资料的访问范围。

### consignments-5

当经办人准备危险货物申报资料时，系统应从本票已复核原件、货项、托运双方及运单中整理底稿，要求逐项提供来源依据。

### consignments-6

当采用空运、海运、公路、铁路或内河运输时，系统应按实际承运段、指定日期及适用地区核对每个货项与授权版本，不得从普通商品名猜测归类。

### consignments-7

当核实多式联运时，系统应逐段列出适用版本与差异，并为涉及美国、中国和澳大利亚的公路段分别记录当地资料和核查依据。

### consignments-9

当另一人批准资料后，系统应允许打印逐段声明核对稿和多式联运汇总，明确签发主体与版本，并将实际签发及回执交给原有的证明和交单流程。

### consignments-10

当原件、货物、行程或适用版本变化时，系统应使受影响底稿无法作为现行证明使用，并保留已办理版本的事实供追溯。

### consignments-11

当货代约定在装载或启运前收妥申报材料时，系统应在相应单票节点、航空收运与海运装载交接核对实际回执和证明有效性。

## 验证

### consignments-4

集成测试应验证文件核实 [[consignments-1](#consignments-1)]、独立复核与版本替代 [[consignments-2](#consignments-2)]、差异和跨机构隔离 [[consignments-3](#consignments-3)]。

### consignments-8

集成测试应覆盖从原件带入货项 [[consignments-5](#consignments-5)]、不同运输方式下的缺项和冲突 [[consignments-6](#consignments-6)] 与跨地区分段核实 [[consignments-7](#consignments-7)]。

### consignments-12

系统测试应验证独立复核、打印与签发 [[consignments-9](#consignments-9)]，集成测试应验证来源变化 [[consignments-10](#consignments-10)]、约定回执与节点 [[consignments-11](#consignments-11)]。
