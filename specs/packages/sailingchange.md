<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# sailingchange: 船名航次变更和影响核对

## 意图

在船期变动或临时换船时让经办人员一并看到客户、订舱和外部单证责任。

## 外部行为

### sailingchange-1

当操作人员核对水路集运的改配通知时，系统应从单独标明新船名及新航次的行识别替换内容，允许逐字段人工确认，列明前后值和来源。

### sailingchange-2

如果通知包含冲突或不明确的替换值、货物已实际装船或已有受保护的提单，则系统应阻止直接换船改航次。

### sailingchange-3

当其他运输方式已有专用执行计划时，系统应保留原有变更通道，阻止在水路改配中绕过专用计划。

### sailingchange-5

当核对船期影响时，系统应提示受影响的订舱、运输单证、需要复查的舱单及每票备货日或客户交期风险，仅展示当前角色有权查看的资料。

### sailingchange-6

当确认改配时，系统应重新核对全部影响记录的版本，保持已发生节点与原始单据，生成必要的订舱核实、补料修订和舱单复核待办。

### sailingchange-7

当准备客户跟进材料时，系统应按更新后的完整船名航次和日期生成各票双语草稿，不向客户透露内部审批资料或原始通知。

## 验证

### sailingchange-4

集成测试应验证双语识别及覆盖 [[sailingchange-1](#sailingchange-1)]、含混内容与装船及单据限制 [[sailingchange-2](#sailingchange-2)] 和跨方式保护 [[sailingchange-3](#sailingchange-3)]。

### sailingchange-8

系统测试应覆盖影响预览 [[sailingchange-5](#sailingchange-5)]、并发变化拦截和单证跟进 [[sailingchange-6](#sailingchange-6)]、客户草稿与历史保留 [[sailingchange-7](#sailingchange-7)]。
