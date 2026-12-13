<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# submissions: 客户补件与收件

## 意图

把客户主动交来的文件和指定补件和单票复核衔接，保留历次原件及签收依据。

## 外部行为

### submissions-1

当员工指定客户补交文件时，系统应核对目标单票、联系人及其单证权限，记录所需文件、对外要求与期限并创建跟进任务。

### submissions-2

当获授权客户提交本票文件时，系统应验证类型和大小，计算摘要并按联系人留存原件，区分主动提交与指定补件。

### submissions-3

当客户更正退回件时，系统应在原请求下留存新版本，防止未处理版本被覆盖或重复提交相同原件。

### submissions-5

当经办人核收文件时，系统应校验原件摘要、展示可核对的提取值并把原件加入待复核单证，不自动认可业务字段。

### submissions-6

当经办人退回文件、终止补件或关闭单票时，系统应保留决定和依据，并在未完成交接时阻止结案及取消。

### submissions-7

当单票已接收客户资料或发出补件要求时，系统应保留客户归属，禁止改户后转用原资料。

### submissions-9

当货主打开有权访问的单票时，系统应支持从该票交件并查看补件期限、历次提交、退回与核收结果。

## 验证

### submissions-4

集成测试应验证补件范围 [[submissions-1](#submissions-1)]、提交规则 [[submissions-2](#submissions-2)] 和重交版本 [[submissions-3](#submissions-3)]。

### submissions-8

集成测试应验证核收和复核分离 [[submissions-5](#submissions-5)]、交接状态约束 [[submissions-6](#submissions-6)] 及委托方保护 [[submissions-7](#submissions-7)]。

### submissions-10

系统测试应验证两端补件和逐次核收 [[submissions-9](#submissions-9)]。
