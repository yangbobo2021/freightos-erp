<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# airprogress: 航空档案与整票进度

## 意图

让不同岗位在航空档案中核对已有运输事实并一次登记，保留须单独确认的业务节点。

## 外部行为

### airprogress-1

当操作人员从航空档案核对单票进度时，系统应按所选运单及方向列出有足额依据且岗位有权登记的连续节点。

### airprogress-2

当未录入已订舱节点时，系统应使用经办人核实的实际确认日和订舱回执，不推测确认日期。

### airprogress-3

当同票拆为多批时，系统应以全部有效批次已完成的首段收运、首段起飞与末段到货交接分别确定对应节点及日期。

### airprogress-4

如果清关、目的地放行、签收或结案仍需独立凭证，则系统应在这些节点前停止并提示下一步。

### airprogress-6

在用户仅预览单票进度期间，系统不得写入单票、任务或节点。

### airprogress-7

当经办人确认预览结果时，系统应重新核对原始单票和航空记录，按单票推进规则在同一事务内登记已展示的节点及后续任务。

### airprogress-8

如果确认时单据、货量、状态或权限已变化，则系统应拒绝使用原方案登记。

### airprogress-10

当单票的下一节点需要补足航空订舱、交接或分单放货依据时，单票页应提供打开对应档案或订舱的操作入口。

## 验证

### airprogress-5

集成测试应核对角色及顺序 [[airprogress-1](#airprogress-1)]、日期来源 [[airprogress-2](#airprogress-2)]、分批与改配 [[airprogress-3](#airprogress-3)] 和独立凭证边界 [[airprogress-4](#airprogress-4)]。

### airprogress-9

系统测试应验证预览无写入 [[airprogress-6](#airprogress-6)]、实际进口交接及计划任务 [[airprogress-7](#airprogress-7)] 和过期预览阻断 [[airprogress-8](#airprogress-8)]。

### airprogress-11

系统测试应验证从进口单票转到航空档案放货后返回签收 [[airprogress-10](#airprogress-10)]。
