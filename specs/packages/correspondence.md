<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# correspondence: 询价往来与补件

## 意图

让货代以同一票询价的原件和回复为依据完成补件、核对及重新报价。

## 外部行为

### correspondence-1

当团队把客户来件、文字、表格、图片或 PDF 放进同一委托时，系统应保留能单独取回的原件、来源及摘要。

### correspondence-2

当同公司重复导入同一来件，或该批中有文件不合要求时，系统应阻止重复或部分入账。

### correspondence-3

当有多个文件时，收件箱应分来源列出可识别的候选值和差异。

### correspondence-4

当经办人请求读取扫描件时，系统应允许在可用设备上本地提取文字供采纳，保留来源和人工改动。

### correspondence-6

当客户补件或更正尚未成交的委托时，收件箱应保存经办人和补件依据，保留此前确认值，并要求重新核实新差异。

### correspondence-7

当补件明确替代旧附件时，系统应保留被替代的历史原件，仅将仍有效的附件转入成交单票。

### correspondence-8

当委托收到补充材料时，系统应阻止执行此前的决策和继续使用此前的报价，保留人工终止和新报价的审计线索。

### correspondence-9

当补件与并发操作冲突、委托已结束或操作者无权访问时，系统应拒绝补录。

### correspondence-11

当委托缺项影响报价时，工作台应结合资料缺口准备可核实的客户追问草稿，并将内部缺口留给受理人。

### correspondence-12

当收到回复时，经办人应能从原始来件复核补充证据、重新比较运价并追查原跟进任务。

### correspondence-13

当客户补件时，系统应撤下原任务中待发送的旧询问，保留人工办结权，并在关联销售机会中提示复核。

### correspondence-14

当客户提供可核实的到达日时，比选应同时受客户要求和作业人指定的时限约束。

## 验证

### correspondence-5

集成测试应核对独立原件 [[correspondence-1](#correspondence-1)]、整批及重复约束 [[correspondence-2](#correspondence-2)]、字段来源 [[correspondence-3](#correspondence-3)] 与识别草案的采纳依据 [[correspondence-4](#correspondence-4)]。

### correspondence-10

集成测试应验证补件后重新核对 [[correspondence-6](#correspondence-6)]、历史原件与继承 [[correspondence-7](#correspondence-7)]、旧决策报价失效 [[correspondence-8](#correspondence-8)] 和写入边界 [[correspondence-9](#correspondence-9)]。

### correspondence-15

系统测试应贯通询问草稿 [[correspondence-11](#correspondence-11)]、补件后比选 [[correspondence-12](#correspondence-12)] 及到达期限 [[correspondence-14](#correspondence-14)]，集成测试应核对销售和原跟进任务的变化 [[correspondence-13](#correspondence-13)]。
