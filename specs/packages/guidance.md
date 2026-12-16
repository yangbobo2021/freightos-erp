<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# guidance: 助手业务解释与分项核实

## 意图

在一次提问中问懂业务概念、核实相关数字并找到有权办理的下一步。

## 外部行为

### guidance-1

当成员询问业务含义、状态差别、流转条件或计算口径时，助手应依据当前岗位可见的双语业务定义 [[semantics-5](semantics.md#semantics-5)] 说明所问各项，不要求选择记录或把术语当成列表条件。

### guidance-2

当成员问及一份询价的状态原因时，助手应重查指定或选中的询价 [[agent-9](agent.md#agent-9)]，指出当前依据和下一步，目标不明或状态不符时说明差异。

### guidance-3

当成员同时询问概念、数量与今天的优先工作时，助手应分开提供解释、相同条件的授权总数和本人截至今天的待办及理由 [[agent-6](agent.md#agent-6)]，不能核实的部分单独澄清。

### guidance-4

当成员询问趋势原因时，助手应区分可比较的实际结果、资料不足和待核实的推断，列明统计范围。

### guidance-5

当成员请求处理业务时，助手应区分建议和可确认的办理准备 [[agent-10](agent.md#agent-10)]，操作不明确时不代选具体变更。

### guidance-6

当模型提出直接回答或组合意图时，助手应按完整问题核对所需依据 [[agent-5](agent.md#agent-5)]，保留已明确的范围、权限和事实来源。

### guidance-7

当模型调用失败或未启用时，助手应使用与在线答复相同的可见业务定义和读取权限，说明实际来源 [[agent-13](agent.md#agent-13)]。

### guidance-8

当成员查看新产生的失败回执时，系统应区分连接、返回格式、工具、参数、权限、证据和事实冲突等已知原因，遵守调用资料限制 [[agent-14](agent.md#agent-14)]。

### guidance-9

当成员在同一对话继续追问术语或相关记录时，助手应只延续本人可见且无歧义的范围 [[agent-11](agent.md#agent-11)]，重新核实当前事实。

### guidance-12

当维护者明确选择实调业务说明时，工具应仅在临时培训机构向指定模型提出一次固定的双阶段解释问题，核对回执、两项权威定义、无业务读取和无业务变更，不允许将降级结果计为通过 [[quality-2](quality.md#quality-2)]。

## 验证

### guidance-10

集成测试应覆盖询价、报价、单票、订舱运输、单证、账款和经营口径的解释 [[guidance-1](#guidance-1)]，验证记录变更 [[guidance-2](#guidance-2)]、分项范围 [[guidance-3](#guidance-3)]、归因限制 [[guidance-4](#guidance-4)] 和办理边界 [[guidance-5](#guidance-5)]。

### guidance-11

集成测试应核对模型提议 [[guidance-6](#guidance-6)]、各类失败回执 [[guidance-8](#guidance-8)] 和追问中的权限 [[guidance-9](#guidance-9)]，系统测试应在桌面和手机核对解释、下一步与离线答复 [[guidance-7](#guidance-7)]。

### guidance-13

集成测试应模拟正确回答、错误选择和未完成请求，检查实调问题、回执与调用上限 [[guidance-12](#guidance-12)]。
