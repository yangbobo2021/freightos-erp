<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# clientpacking: 装载方案与包件标签

## 意图

在一票货的授权范围内共同核对分组、件重体积、装箱单与包件标签。

## 外部行为

### clientpacking-1

当主管授予装载资料权限时，系统应要求同时授权查货，允许限制在指定单票，按联系人分开管理草稿和历史版本。

### clientpacking-2

当发货人分配货物时，系统应支持逐行填写及批量导入，按运输单元汇总包件、毛净重和体积，以单件尺寸计算行体积并核对单票差额。

### clientpacking-3

当发货人管理方案时，系统应允许保存、提交、撤回和按退补意见修订，核对版本及原件摘要，阻止同票并行生效。

### clientpacking-5

当员工核收装载方案时，系统应重核单票和合计差异，保留员工回复，可在单票允许时将核实的明细转为货物行，并继续使用相应专项审核限制。

### clientpacking-6

当货物资料变化、撤回核收或单票取消时，系统应保留历史记录并停止按失效版本生成包件标签。

### clientpacking-7

当货代办理实际装载和运输节点时，系统应继续按实物凭据办理，不得将客户装载计划作为已完成的节点。

### clientpacking-9

当客户查看核收后的清单时，系统应提供对应版本的装箱单，按包件范围生成带有唯一件号、所属组、路线和运单标识的可打印标签。

### clientpacking-10

当打印航空和其他运输标签时，系统应按原授权隐藏非直单主单号和他票信息，标明内部件号用途并记录标签生成范围。

### clientpacking-12

当客户录入单件尺寸或修改带有单件尺寸的件数时，门户应接受以厘米计的整数和两位小数，重新核对总体积，保留按行直接填报的体积。

## 验证

### clientpacking-4

集成测试应验证装载权限 [[clientpacking-1](#clientpacking-1)]、计算和导入 [[clientpacking-2](#clientpacking-2)] 及提交流转 [[clientpacking-3](#clientpacking-3)]。

### clientpacking-8

集成测试应验证复核与转入 [[clientpacking-5](#clientpacking-5)]、变更约束 [[clientpacking-6](#clientpacking-6)] 和实物进度独立 [[clientpacking-7](#clientpacking-7)]。

### clientpacking-11

系统测试应验证双端装载清单和标签 [[clientpacking-9](#clientpacking-9)]，集成测试应验证内容范围和生成记录 [[clientpacking-10](#clientpacking-10)]。

### clientpacking-13

系统测试应在手机宽度验证导入装箱单、改件数、保存草稿、再次修改及重新提交时的尺寸与行体积 [[clientpacking-12](#clientpacking-12)]。
