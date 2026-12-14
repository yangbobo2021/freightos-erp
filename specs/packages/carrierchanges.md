<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# carrierchanges: 承运改期来件

## 意图

让操作与调度从承运人原始通知定位实际海运集运或空运航班，一次核对变更、受影响业务和后续工作。

## 外部行为

### carrierchanges-1

当操作员导入承运人的改期文字、电子邮件或可读文件时，系统应记录当前机构、原始依据、校验值和办理岗位，阻止同机构重复入件并保留处理结果。

### carrierchanges-2

当定位业务时，系统应按本机构的运输方式、单据和班次证据列出有依据的候选及出处，明确重复班次、相互冲突和未定位的编号，并允许有权人员补充已核实的检索依据。

### carrierchanges-3

当核对新旧时刻时，系统应标出原文位置、冲突及不完整项，分清海运日历日与起降机场当地时刻，阻止隐式选择有歧义的时刻。

### carrierchanges-5

当核对空运改期或停航时，系统应复用订舱和衔接检查，列出实际涉及的分单、客户交期、待复核航段及需要重新安排的运输。

### carrierchanges-6

当核对海运改期时，系统应复用既有船期和单证控制，列出受影响的客户、备货日、交期和需重新核实的文件，并保留已发生的作业。

### carrierchanges-7

当经办人员记录承运通知影响时，系统应校验授权、版本、明确选择、核对依据和完整影响范围，通过后一次更新内部计划并产生跟进，不得自动对外发送、订舱或确认承运。

### carrierchanges-9

当读取已处理来件时，系统应列明采用的字段、人工改值和办理人，逐次追到相关原单、受影响业务和实际任务进展。

### carrierchanges-10

当来件无须变更或误判时，系统应允许经办人记录依据并归档，保留更正路径，不得抹除已生效的业务。

### carrierchanges-11

当从智能作业入口办理时，系统应提供来件分流、原文核对和可追溯的行动选项，并按岗位限制原件及变更入口。

### carrierchanges-13

当来件误分为空运或海运时，有权成员应能在发生首笔变更前更正分类和经办人并记录理由，收到过同一原件仍应指向同一记录。

### carrierchanges-14

当来件含有未读扫描附件时，系统应支持逐份在本地读取并标出页码、缺页与存疑行，保存前应复核成员和来件版本，办理过变更的原文不得覆盖。

### carrierchanges-15

当成员分派、接手或归档承运通知时，系统应在待处理和岗位交接中显示当前尚未完成且有权限的责任。

### carrierchanges-17

当粘贴的承运通知在提运单、跟踪号、船名、航班或航次字段含有形似内部业务编号的运输标识时，自动分流应保留承运原文核对路径，仍应区分字段外的明确查询。

## 验证

### carrierchanges-4

系统测试应核对原件和去重 [[carrierchanges-1](#carrierchanges-1)]、跨公司隔离与多候选 [[carrierchanges-2](#carrierchanges-2)]、日期冲突和时区 [[carrierchanges-3](#carrierchanges-3)]。

### carrierchanges-8

集成测试应验证航空衔接和停航 [[carrierchanges-5](#carrierchanges-5)]、海运节点和凭证约束 [[carrierchanges-6](#carrierchanges-6)]、并发变化、授权与幂等 [[carrierchanges-7](#carrierchanges-7)]。

### carrierchanges-12

系统测试应验证执行后回查 [[carrierchanges-9](#carrierchanges-9)]、误判与更正 [[carrierchanges-10](#carrierchanges-10)]、中英文来件及常用屏幕 [[carrierchanges-11](#carrierchanges-11)]。

### carrierchanges-16

系统测试应验证错分纠正和岗位权限 [[carrierchanges-13](#carrierchanges-13)]、扫描件与版本 [[carrierchanges-14](#carrierchanges-14)]、交接和待处理 [[carrierchanges-15](#carrierchanges-15)]。

### carrierchanges-18

系统测试应核对海空运外部标识与内部编号相同或包含内部编号时的分流、原文和明确查询 [[carrierchanges-17](#carrierchanges-17)]。
