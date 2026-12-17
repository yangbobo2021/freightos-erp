<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# capabilities: 业务能力发现和逐项回答

## 意图

让经办人能连续追问多项操作、当前依据及可接管的下一步 [DR-008](../decisions/008-capability-dialogue.md)。

## 外部行为

### capabilities-1

当成员使用新版模型问答时，系统应向模型提供本次完整问题和当前岗位可用的标准业务能力，不以本地术语命中限制候选 [[agent-2](agent.md#agent-2)]。

### capabilities-2

当问题包含多项要求时，助手应分项关联用户原话、回答和可核查来源，明确指出漏项、依据不足或不支持的部分。

### capabilities-3

当成员询问操作方法时，助手应提供所选业务能力的真实路径、适用条件和操作后果，查询与方法说明不得代替正式办理 [[interaction-5](interaction.md#interaction-5)]。

### capabilities-4

当成员跨轮追问已有建议时，系统应依序关联本人可见的建议并按当前选择、权限和记录版本重新核实 [[agent-11](agent.md#agent-11)]。

### capabilities-5

当成员要求准备业务时，助手应保持草稿可编辑，避免静默覆盖或绕开预览、确认及审批 [[interaction-6](interaction.md#interaction-6)]。

### capabilities-6

当成员另行选择工具回查时，助手应只以明确说明的有限结果补充至多一次模型调用，与工作量建议 [[agent-12](agent.md#agent-12)] 共用上限并逐次核实回执 [[agent-14](agent.md#agent-14)]。

### capabilities-7

当模型或部分工具不能提供依据时，助手应保留其他已核实结果和实际调用状态，不以重试、泛化定义或虚构操作掩盖缺口。

### capabilities-8

当维护者明确选择真实模型验收时，工具应以独立的虚构培训机构、有限请求和真实浏览器核对多目标答复、追问、实际入口及业务副作用，排除模拟或降级通过 [[quality-2](quality.md#quality-2)]。

### capabilities-11

当同一请求包含依赖条件或限制时，系统应保留相应原话，阻止缺少前项依据的后续建议冒充可办理结果。

### capabilities-12

当成员要求核对更正影响时，系统应按授权对象复用更正规则展示可验证的金额变化、受限原因与凭据，保留确认前的原始账款 [[settlement-5](settlement.md#settlement-5)]。

### capabilities-14

当一个操作目标附带后续步骤时，系统应以有序主入口续接指代，保留关联步骤的名称与入口，不能将后续步骤插入其他目标的序号 [[capabilities-4](#capabilities-4)]。

### capabilities-15

当成员在记录上核对可用操作时，模型应能区分不同操作适用的对象类型，服务端应以授权对象验证目标，缺少所需对象时不得推测 [[capabilities-3](#capabilities-3)]。

### capabilities-16

当回查涉及多段原话时，系统应按原业务目标逐项核对回查覆盖，明确指出缺少目标或原话关联错误的原因，不得追加重试 [[capabilities-6](#capabilities-6)]。

### capabilities-18

当成员核对供应商回价时，系统应分别说明预计到达相对已登记交付期限的结果和可比总采购成本，缺失备货日或交期须交代估算口径 [[rfq-25](rfq.md#rfq-25)]。

### capabilities-20

当成员经中间列表返回同一选中对象后续办时，系统应保存最后到达的视图和对象，防止排队中的列表状态覆盖选择 [[threads-1](threads.md#threads-1)]。

### capabilities-21

当业务操作可以生成未提交文稿或核实当前数值时，所属模块应声明可准备的内容或绑定的只读工具，问法和入口不得扩大这些能力 [[capabilities-5](#capabilities-5)]。

### capabilities-22

当模型提出澄清时，系统应把尚待补充的要求与核实结果区分，避免在缺少依据时断言系统支持或不支持某项操作，继续提供上一轮仍可见的有序建议 [[capabilities-4](#capabilities-4)]。

### capabilities-24

当成员允许模型回查比价时，系统应提供已核算字段的说明及交期、成本与时效的结论类别，不得附带承运人、业务日期或金额 [[capabilities-6](#capabilities-6)]。

### capabilities-25

当同一对象的操作说明和影响核实分别回答时，系统应按前置关系排列，保留每项目标，并对相同版本的同一影响只展示一份余额变化 [[capabilities-12](#capabilities-12)]。

### capabilities-26

当操作处于文稿准备、表单准备或当前记录检查阶段时，助手应以业务模块核实的内容说明办理状态，禁止规划和回查中的自由文字替代实际联络凭据或操作回执 [[capabilities-5](#capabilities-5)]。

### capabilities-28

当结构化规划未通过核对时，回执应区分服务响应、内容解析、计划结构、目标引用和导航选项问题，限用固定分类，不记录原始回复。

### capabilities-29

当成员允许降级且模型不能形成可用计划时，助手应保留仍能在本地核实的独立身份、日历与工作依据，同时明确显示未完成的模型处理 [[capabilities-7](#capabilities-7)]。

### capabilities-31

当模型将分开的请求合入同一静态说明时，系统应按各项目标原文核对独立依据，不能因其中一项省略问号就将上级概念当作完整答案 [[capabilities-2](#capabilities-2)]。

### capabilities-32

当询问涉及联络的操作时，无论是否选中记录，助手均应从业务能力和经核实的记录说明文稿与联络状态，不得使用模型自由文字作联络证明 [[capabilities-26](#capabilities-26)]。

### capabilities-33

当用户在多目标助手中提出适用独立字段辨认协议的视图查询时，系统应遵守字段外发范围 [[modeluse-12](modeluse.md#modeluse-12)]，用户核准措辞并重新提问前不得查询 [[modeluse-13](modeluse.md#modeluse-13)]。

### capabilities-35

当操作能够登记业务事实或完成正式办理时，系统应仅使用业务模块和实时核验结果说明其条件与后果，无论文稿、记录选择或额外核查是否存在，均不得展示或保存模型拟造的办理凭据 [[capabilities-32](#capabilities-32)]。

### capabilities-36

当更正涉及预款抵扣时，助手应同时核对费用与原预款的余额变化 [[funds-10](funds.md#funds-10)]，预款退回处理中应说明实际限制 [[funds-11](funds.md#funds-11)]，不得提供不可执行的影响预览 [[capabilities-12](#capabilities-12)]。

### capabilities-39

当成员询问客户跟进时，助手应按当前选中询价或明确编号核对在办状态，无记录时可说明办理方法，已结束时应按业务页面的可用性说明限制 [[capabilities-3](#capabilities-3)]。

### capabilities-40

当成员询问下一步及责任时，助手应分别提供授权操作依据和当前责任 [[ownership-10](ownership.md#ownership-10)]，区分岗位与具体人员，缺少唯一对象时应说明范围并给出可验证的候选或选择入口。

### capabilities-41

当成员点击关联步骤时，助手应按主入口相同的对象与前提检查 [[capabilities-15](#capabilities-15)] 定位目标区、引导选择或说明阻塞，保留主问题序号。

## 验证

### capabilities-42

集成测试应核对多项理解和责任依据 [[capabilities-40](#capabilities-40)]，系统测试应在真实模型答复中核对实际人员并点击入口，对照未选、已选和受阻的关联步骤 [[capabilities-41](#capabilities-41)]。

### capabilities-9

集成测试应验证能力发现 [[capabilities-1](#capabilities-1)]、问题覆盖 [[capabilities-2](#capabilities-2)]、回查边界 [[capabilities-6](#capabilities-6)] 和显式降级 [[capabilities-7](#capabilities-7)]，以跨模块未知问法和错误模型提议校验。

### capabilities-17

集成测试应区分目标与后续步骤 [[capabilities-14](#capabilities-14)]、当前对象与其他入口 [[capabilities-15](#capabilities-15)]、目标和原话的覆盖 [[capabilities-16](#capabilities-16)]。

### capabilities-19

集成测试应核对供应商交期与费用比较 [[capabilities-18](#capabilities-18)] 和回查范围 [[capabilities-24](#capabilities-24)]，覆盖无交期、超过交期、含附加费和不可直接比较的条件。

### capabilities-23

集成测试应核实文稿和工具的声明 [[capabilities-21](#capabilities-21)]、无依据的澄清 [[capabilities-22](#capabilities-22)] 及同一读取回答多个相关问题的范围。

### capabilities-13

集成测试应核对依赖无法满足时的独立回答 [[capabilities-11](#capabilities-11)]、授权范围内的更正测算 [[capabilities-12](#capabilities-12)] 和相关目标下预览去重 [[capabilities-25](#capabilities-25)]。

### capabilities-30

集成测试应核对结构失败分类 [[capabilities-28](#capabilities-28)]、局部可用事实 [[capabilities-29](#capabilities-29)]、不重试和拒绝使用未验证的工具选择。

### capabilities-27

集成测试应核对真实联络缺失时的登记边界 [[capabilities-26](#capabilities-26)]，分别验证首轮、回查与原业务提交，保留合法草稿并阻止虚假办理声明及写入。

### capabilities-10

系统测试应验证桌面与手机上的操作依据 [[capabilities-3](#capabilities-3)]、建议续办 [[capabilities-4](#capabilities-4)]、人工接管 [[capabilities-5](#capabilities-5)] 和返回原对象后跨设备恢复 [[capabilities-20](#capabilities-20)]，实调验收 [[capabilities-8](#capabilities-8)] 单独记录模型、结果和成本。

### capabilities-34

集成测试应核查不同分隔符下的错误合并与独立目标 [[capabilities-31](#capabilities-31)]、有无选中记录时的首轮和回查 [[capabilities-32](#capabilities-32)]，以及开启助手后完整视图查询的字段发送范围 [[capabilities-33](#capabilities-33)]。

### capabilities-37

集成测试应对无文稿的客户跟进、供应商联络、对客报价、承运人回执及新增动作核对首轮和回查中的登记来源 [[capabilities-35](#capabilities-35)]，覆盖未选择、在办、已结束 [[capabilities-39](#capabilities-39)] 及非主入口，核对保存的答复和实际业务记录。

### capabilities-38

集成测试应对照整笔和单项抵扣的预览、实际更正与退款前后限制 [[capabilities-36](#capabilities-36)]，验证其他费用余额、原申请及核销记录。
