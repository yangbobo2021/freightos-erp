<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# interaction: 视图指令与人工接管

## 意图

把人和助手看到的业务范围保持一致。通过有权限的视图完成导航和准备工作，把正式执行留给经过确认的业务动作。

## 外部行为

### interaction-1

当成员以自然语言或结构化指令调整视图时，系统应在可见业务内打开或切换页面、按指定条件筛选、排序、分组、设置列与统计。

### interaction-2

当成员要求选中、高亮或展开证据时，系统应只定位本机构有权查看的记录，未知条件应明确指出。

### interaction-3

当成员手动更改页面、筛选、选择、表单或步骤后，助手应以最新状态继续交流，复核版本，支持在两端接续。

### interaction-5

当成员问答、导航或分析时，系统应直接完成只读操作，不得自动确认、过账、发信或执行模型提供的指令。

### interaction-6

当成员要求修改业务时，系统应仅生成可编辑草稿并标明变化，正式执行须走统一预览、明确确认与原有审批。

### interaction-8

当成员对选中的单项费用用中英文准备收款或付款核销时，助手应在本地核对原币、方向、金额精度、日期、流水和费用版本，生成可编辑草稿。

### interaction-9

当对话已有未处理的业务草稿或待确认的方案时，新指令不得静默替换它，明确修订草稿时应保留其他字段。

## 验证

### interaction-4

系统测试应验证自然语言与人工交替调整视图 [[interaction-1](#interaction-1)]、记录和真实来源定位 [[interaction-2](#interaction-2)] 及接续后的上下文 [[interaction-3](#interaction-3)]。

### interaction-7

集成测试应核对只读权限边界 [[interaction-5](#interaction-5)] 及人工复核前后业务状态 [[interaction-6](#interaction-6)]。

### interaction-10

系统测试应跨端核对收款草稿、预览、人工改正与确认 [[interaction-8](#interaction-8)]。

### interaction-11

集成测试应验证币种、方向、权限、过期记录和旧草稿保护 [[interaction-8](#interaction-8)]、[[interaction-9](#interaction-9)]。
