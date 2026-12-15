<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# dialogue: 助手接入与首次对话

## 意图

让经办人从自然对话进入授权业务，知道资料会交给谁、回答来自哪里。

## 外部行为

### dialogue-1

当维护者为本机配置智谱标准测试凭据时，配置工具应隐藏输入，将凭据独立保存在当前用户的私有目录中，不启用机构或发送任何请求。

### dialogue-2

当用户选择智谱协助时，服务端应仅以智谱专用凭据访问标准接口的 glm-5.3-flash，校验响应完整性和约定格式，禁止向其他服务回退。

### dialogue-3

当资料接收方发生改变时，系统应在原有启用条件 [[operations-37](operations.md#operations-37)] 之外要求管理员确认新服务商。

### dialogue-4

当实例采用本机测试凭据时，系统应只允许培训空间选用外部模型，隔离实例继续排除外部配置 [[sandbox-2](sandbox.md#sandbox-2)]。

### dialogue-5

当经办人用中文或英文问候、询问身份或能力时，助手应区分问候和功能说明，按当前岗位介绍可用的下一步，保留同一句中明确提出的业务问题。

### dialogue-6

当成员明确选用模型进行普通对话时，助手应只发送本次问题和允许的功能选项，支持上下文的客户端可按已说明的范围 [[agent-2](agent.md#agent-2)] 补充资料，按实际范围记录调用 [[modeluse-1](modeluse.md#modeluse-1)]。

### dialogue-7

当对话涉及具体业务时，助手应引导到获授权的只读查询 [[interaction-5](interaction.md#interaction-5)]，明确未确定的条件 [[questions-6](questions.md#questions-6)]，不将模型生成的内容当作机构事实。

### dialogue-8

当用户选择处理方式时，助手应标明服务商、模型、发送范围及不可用的原因，本机管理员可在连接设置中查看隐藏输入的配置方法。

### dialogue-9

当用户查看当次或历史答复时，助手应展示这次实际采用的方式、可辨识的失败情况 [[operations-38](operations.md#operations-38)] 及可继续的本地路径。

### dialogue-13

当管理员在已启用的机构测试连接时，系统应仅发送固定问候和允许的功能选项，在服务商确实返回有效答复后显示验证时间。

### dialogue-14

当维护者明确运行本机首次交流实调时，检查工具应在独立临时库中对两句固定的首次交流各请求一次模型，再用两票虚构业务在本地复核空运出口范围，失败时不得自动重试或以模拟代替实调 [[quality-2](quality.md#quality-2)]。

### dialogue-15

当用户在同一会话中选择先前提供的功能名称或序号时，助手应重新检查权限并在本地办理该项只读查询或视图调整。

### dialogue-16

当本机测试凭据新增、更新、移除或失去私有文件权限时，服务应在后续请求中复核当前配置，无需为此重启。

### dialogue-18

当维护者单独选择个人待办实调时，检查工具应在独立临时库以虚构任务核对一次模型选择 [[questions-86](questions.md#questions-86)] 和本地逾期追问，失败即停，不能重试或以降级结果通过。

### dialogue-20

当成员明确选择助手问答方式时，当前浏览器应为本账号、本机构和当前授权记住该选择，在新建、恢复、重开对话和刷新时沿用，未选择时使用本地规则。

### dialogue-21

当助手准备沿用外部问答选择时，系统应复核成员、机构授权、服务商和型号，任一不符或已切回本地时不得依据旧选择外发资料。

### dialogue-22

当助手从仅限本地的入口接收问题时，系统应在本地完成该次处理，保留独立的问答选择 [[decisions-18](decisions.md#decisions-18)]。

### dialogue-23

当成员核对答复来源时，助手应区分未调用、模型返回和失败降级，向有权人员提供对应的调用回执入口 [[modeluse-9](modeluse.md#modeluse-9)]。

### dialogue-26

当管理员测试模型连接时，设置页应说明测试与个人问答方式相互独立并保持原来的问答选择 [[dialogue-20](#dialogue-20)]。

## 验证

### dialogue-10

系统测试应验证凭据保存 [[dialogue-1](#dialogue-1)] 与实例范围 [[dialogue-4](#dialogue-4)]，集成测试应核对真实协议的请求和异常响应 [[dialogue-2](#dialogue-2)] 及更换服务商的授权 [[dialogue-3](#dialogue-3)]。

### dialogue-11

集成测试应验证问候和能力 [[dialogue-5](#dialogue-5)]、外发内容 [[dialogue-6](#dialogue-6)] 与跨轮业务问题 [[dialogue-7](#dialogue-7)]。

### dialogue-12

系统测试应核对桌面及手机的选择 [[dialogue-8](#dialogue-8)]、当前和历史处理方式与失败恢复 [[dialogue-9](#dialogue-9)]。

### dialogue-17

系统测试应核对管理员连接测试 [[dialogue-13](#dialogue-13)]，集成测试应核对实调的请求上限与资料范围 [[dialogue-14](#dialogue-14)]、跨轮选择和岗位变化 [[dialogue-15](#dialogue-15)] 及凭据生效和撤销 [[dialogue-16](#dialogue-16)]。

### dialogue-19

集成测试应以模拟响应验证个人待办实调的请求内容、次数、期限筛选和范围错误 [[dialogue-18](#dialogue-18)]。

### dialogue-24

系统测试应在桌面和手机核对新建、恢复、关闭重开和刷新后的问答选择 [[dialogue-20](#dialogue-20)]、授权失效与主动退出 [[dialogue-21](#dialogue-21)]、本地入口 [[dialogue-22](#dialogue-22)]、回执 [[dialogue-23](#dialogue-23)] 和独立的连接测试 [[dialogue-26](#dialogue-26)]。

### dialogue-25

集成测试应核对授权变更后旧选择无法发起外部请求 [[dialogue-21](#dialogue-21)] 和当次答复与调用回执的对应关系 [[dialogue-23](#dialogue-23)]。
