<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# operations: 海运出口

## 意图

让同一工作空间的货代团队从收件推进到结算，并可在业务记录上复核每项决策。

## 外部行为

### operations-1

当用户访问业务资源时，系统应按当前有效成员身份限定可读写的工作空间及角色权限。

### operations-2

当用户提交业务变更时，系统应原子地保存业务结果和包含时间、操作人、对象及动作的审计记录。

### operations-3

当操作人员导入委托时，收件箱应保留原文并提供可复核的货物和航线字段草案。

### operations-4

当操作人员选用运价时，报价应保留成本、销售价、币种、箱型、数量、有效期及客户快照。

### operations-5

当团队登记批准报价的客户确认凭据时，系统应将同一报价转换为唯一一票业务并继承报价收支。

### operations-6

当操作人员安排装运时，系统应将同航线单票与集运、货柜及订舱凭据关联。

### operations-7

当操作人员推进运输节点时，系统应按顺序核查前置证据并记录进度。

### operations-8

当单证与业务数据存在差异时，工作台应显示差异字段和可追溯的来源值供人工复核。

### operations-9

当财务人员登记核销时，系统应按币种及收付方向核验剩余金额并保留凭据。

### operations-10

当成员请求辅助处理时，助手应仅对授权范围内的数据给出分析或待确认草稿。

### operations-11

当成员查看运营总览时，系统应按工作空间汇总计划航线、任务和业务指标。

### operations-16

当本机首次初始化时，系统应仅创建一个组织及其管理员，生产环境仅接受交互式初始化命令。

### operations-17

当管理员签发邀请时，系统应生成可撤销、限所选岗位且二十四小时内仅可接受一次的入组凭证。

### operations-18

当管理员调整成员身份时，系统应保护管理员自身权限并在目标成员的下一次请求执行变更。

### operations-19

当登录失败时，系统应在同一来源和账号连续失败八次后限制登录十分钟。

### operations-21

给定同一有效成员，当成员使用同一幂等标识重试业务写入时，系统应向相同请求重放成功结果，对内容不同的请求返回冲突。

### operations-22

当成员修改带版本的记录时，系统应拒绝与当前版本不一致的写入。

### operations-23

当主管或管理员审批草稿报价时，系统应在批准前检查有效期及亏损说明，拒绝时要求填写原因。

### operations-24

当成员引用运价时，系统应按有效期、航线、承运人、箱型、币种和买价核验引用的一致性。

### operations-26

当单票进入已配置的运输阶段时，工作流应按启用的每条规则及节点日期偏移量生成一项关联任务。

### operations-27

当主管取消装箱前未登记账单的业务时，系统应保留原因、释放在用柜、作废预估费用并结束关联任务。

### operations-28

当主管结案时，系统应要求已签收、已还柜、全部任务已处理、账单结清或作废且单证复核通过。

### operations-29

当财务查看业务收支时，系统应分币种显示非作废应收减应付的预计毛利与已登记账单的未结余额。

### operations-30

当主管冲销未结案业务的核销流水时，系统应保留原流水与冲销原因，并按冲销金额恢复账单余额。

### operations-32

当用户导入 EML 时，收件箱应保留正文及支持格式的具名附件，按内容去重并随成交转入单票。

### operations-33

当用户上传文本、表格、PDF 或图片时，单证库应保留原件并将识别字段与人工复核结果分开追溯。

### operations-34

当单证归档时，系统应保留归档原因及原件，并将该单证排除在活动差异之外。

### operations-36

当用户初始化时选择培训数据，系统应在独立空间写入虚构案例，并使正式空间保持空白。

### operations-37

当成员开启外部分析请求时，服务端应要求模型已配置、管理员已启用且用户具备非只读权限。

### operations-38

当提供商失败或模型输出不完整时，服务端应返回可辨识的失败状态并保留业务原值。

### operations-39

当用户按日期查看经营统计时，系统应以新建业务、实际登记的开船节点和新建费用各自对应的日期汇总。

### operations-41

当操作员进入单票时，工作台应提供航次、节点及其凭据、货柜、单证、收支和任务的联查与下一步提示。

### operations-42

当用户打印已批准或已成交的客户报价时，输出应仅列示面向客户的信息并排除内部买价、毛利、审批信息及内部备注。

### operations-43

当成员切换中文或英文时，工作台应保留所在业务记录和操作上下文。

### operations-44

当成员导出业务清单时，系统应遵循当前工作空间、角色及筛选条件输出数据。

### operations-46

当收件箱导入具名 EML 时，系统应保存可下载的邮件原件及其校验值。

### operations-47

当收件人核对委托时，界面应标示原文和附件中相互冲突的候选字段及来源，并要求对差异作显式决定。

### operations-48

当销售从委托创建报价时，系统应在委托完成复核后将已确认的货物资料冻结为该报价的快照。

### operations-49

当客户确认报价转单时，单票应继承成交时指定的航线、报价及该报价保存的已复核货物快照。

### operations-50

当用户请求对支持的原件执行本机图文识别时，系统应在可用设备上本地运行并在人工采纳前保持业务记录不变。

### operations-51

当收件人查看客户建议时，系统应仅按发件邮箱匹配当前空间的有效客户，并由收件人确认关联。

### operations-53

当成员查看单票时，工作台应根据待核对的单证、运输计划、节点条件和未结费用提供带来源的跟进建议。

### operations-54

当非只读成员采纳建议时，工作台应允许编辑标题、说明、期限和负责人，并等待明确保存后创建一项关联任务。

### operations-55

当成员保存跟进建议时，系统应复核原始依据仍然成立并避免同一票为同一问题重复创建未完成的跟进任务。

### operations-56

当有外部模型权限的成员请求润色跟进建议时，系统应只发送该建议所需的摘要并返回供用户修改的文本草案。

### operations-58

当成员编制报价时，系统应允许在每柜海运费以外登记按票或按柜计量的多币种附加费及往来方。

### operations-59

当主管审批报价时，系统应分币种计算海运费与附加费的收支，任一币种汇总亏损时要求审批说明。

### operations-60

当报价成交时，系统应为各项目非零收支分别生成对应原币预估费用。

### operations-61

当用户生成客户报价稿时，系统应排除零售价的成本项目与应付单位信息。

### operations-63

当成员导入客户或运价清单时，系统应提供列模板并对 CSV 或 XLSX 数据执行不落库的逐行校验。

### operations-64

当成员确认导入时，系统应在当前工作空间权限内复核预览凭据与重复项，并仅在全批次有效时新增全部记录。

### operations-65

当主管审查批量导入时，操作日志应关联文件摘要、批次和新建记录。

### operations-67

当财务按往来单位查看账龄时，系统应在当前工作空间按收付方向和币种汇总有效未结金额，并按到期日区分未逾期、1 至 30、31 至 60、61 至 90 和超过 90 天。

### operations-68

当财务登记一笔多行收付时，系统应核对往来单位、方向、原币、实收付金额、各行版本及余额，任一项不符时整笔拒绝。

### operations-69

当登记收付成功时，系统应以唯一业务流水关联本次全部核销记录，并在冲销后保留原金额与当前有效金额。

### operations-70

当财务打印往来对账单时，输出应仅包含所选往来单位、方向和币种的未结项目及其合计。

### operations-72

当实例维护者执行备份时，维护工具应从当前数据库生成一致的快照与校验摘要，包含原件、业务数据和审计记录。

### operations-73

当维护者恢复到独立目标时，工具应校验快照并拒绝已存在的目标，同时保留原业务库。

### operations-74

当实例处于生产模式时，应用应要求 PostgreSQL、显式配置的域名和独立密钥，并只经受信任代理或加密连接提供工作空间。

### operations-76

当新委托发件邮箱匹配当前工作空间内历史复核记录时，系统应从同客户、相近文本且未归档的委托中筛选至少两份一致的历史依据，只建议缺少的航线端点、箱型、贸易条款、品名及收发货人。

### operations-77

当成员采纳相似委托建议时，客户端应仅补入尚空白的字段，在人工保存前允许改动或还原。

### operations-78

当成员保存含历史补全的复核结果时，系统应核验依据仍有效，记录来源编号、版本及采纳和改动的字段。

### operations-80

当复核信息不完整的询价邮件时，收件箱应允许保存缺少箱量或箱型的复核结果，相关报价草稿须保留缺项供销售人员填写。

### operations-82

当操作人员用中文或英文请求比价时，助手应根据工作空间当日有效的同航线、同箱型运价，分别按币种给出最低买价与最短运输天数、基础海运费总额及来源，不推断其他费用与舱位。

### operations-83

当销售人员从运价比较中选用报价时，系统应将所选运价和确定的箱量带入待确认草稿，保存前重验运价，不得自动批准或发出报价。

### operations-84

当助手在单票上下文中收到带明确单票编号的问题时，系统应以指定的唯一编号为准，在多编号时提示分次查询。

### operations-85

当助手起草客户进度通知时，系统应将提供给外部模型的单票资料限制在单号、航线、运输状态、船名航次、计划日期及可核验的节点日期。

## 验证

### operations-12

给定两个工作空间和多个角色，集成测试应断言操作受成员权限限定 [[operations-1](#operations-1)]，且成功变更具有对应审计记录 [[operations-2](#operations-2)]。

### operations-13

给定一份委托，系统测试应验证原文提取 [[operations-3](#operations-3)]、报价快照 [[operations-4](#operations-4)] 和确认转单唯一性 [[operations-5](#operations-5)]。

### operations-14

给定出口业务，集成测试应验证集运和货柜关联 [[operations-6](#operations-6)]、节点顺序 [[operations-7](#operations-7)]、差异来源 [[operations-8](#operations-8)] 及核销金额 [[operations-9](#operations-9)]。

### operations-15

给定可访问的业务，系统测试应验证助手范围 [[operations-10](#operations-10)] 与总览指标 [[operations-11](#operations-11)]。

### operations-20

给定新实例，系统测试应验证本机首次初始化的唯一性 [[operations-16](#operations-16)]、单次邀请 [[operations-17](#operations-17)]、角色停用的时效 [[operations-18](#operations-18)] 以及失败登录限制 [[operations-19](#operations-19)]。

### operations-25

给定两名协作者，报价集成测试应断言幂等重放 [[operations-21](#operations-21)]、旧版本冲突 [[operations-22](#operations-22)]、亏损审核要求 [[operations-23](#operations-23)] 和运价核对 [[operations-24](#operations-24)]。

### operations-31

在完整出口路径中，集成测试应检验规则触发 [[operations-26](#operations-26)]、取消后的资源状态 [[operations-27](#operations-27)]、结案条件 [[operations-28](#operations-28)]、分币种利润 [[operations-29](#operations-29)] 和冲销余额 [[operations-30](#operations-30)]。

### operations-35

给定带装箱单的邮件，系统测试应验证附件继承 [[operations-32](#operations-32)]、原件下载及复核差异 [[operations-33](#operations-33)] 和归档状态 [[operations-34](#operations-34)]。

### operations-40

给定两个空间，集成测试应验证培训隔离 [[operations-36](#operations-36)]、外部模型启用条件 [[operations-37](#operations-37)]、失败后的原始数据 [[operations-38](#operations-38)] 和日期分析 [[operations-39](#operations-39)]。

### operations-45

给定已成交的出口记录，系统测试应核对单票联查 [[operations-41](#operations-41)]、报价打印内容 [[operations-42](#operations-42)]、界面语言切换 [[operations-43](#operations-43)] 和导出范围 [[operations-44](#operations-44)]。

### operations-52

给定带冲突装箱单的邮件，集成测试应验证原件复现 [[operations-46](#operations-46)]、差异确认 [[operations-47](#operations-47)]、报价快照 [[operations-48](#operations-48)]、转单继承 [[operations-49](#operations-49)]、识别草稿 [[operations-50](#operations-50)] 和客户建议范围 [[operations-51](#operations-51)]。

### operations-57

对于含差异业务，系统测试应验证建议与上下文 [[operations-53](#operations-53)]、确认前无任务写入 [[operations-54](#operations-54)]、并发重复与过期建议防护 [[operations-55](#operations-55)] 和模型草稿的适用范围 [[operations-56](#operations-56)]。

### operations-62

给定一票多柜、含多个币种及纯成本项目的业务，系统测试应验证计量 [[operations-58](#operations-58)]、亏损审批 [[operations-59](#operations-59)]、转单金额 [[operations-60](#operations-60)] 及客户输出范围 [[operations-61](#operations-61)]。

### operations-66

给定含重复项与格式错误的清单，系统测试应核对模板及预览 [[operations-63](#operations-63)]、整批提交或回滚 [[operations-64](#operations-64)] 与审计线索 [[operations-65](#operations-65)]。

### operations-71

给定含部分核销和逾期的多币种账单，集成测试应验证账龄分组 [[operations-67](#operations-67)]、跨单核销的一致性 [[operations-68](#operations-68)]、流水追溯 [[operations-69](#operations-69)] 与对账单范围 [[operations-70](#operations-70)]。

### operations-75

给定带有原件的业务库，系统测试应检验备份校验 [[operations-72](#operations-72)]、恢复等价及防覆盖 [[operations-73](#operations-73)]，并在独立 PostgreSQL 实例复核生产约束 [[operations-74](#operations-74)]。

### operations-79

给定多个空间和多个发件人，系统测试应验证历史建议范围及一致性 [[operations-76](#operations-76)]、采纳与还原 [[operations-77](#operations-77)]、保存时重新校验及审计 [[operations-78](#operations-78)]。

### operations-81

系统测试应检验部分复核结果生成的报价草稿不会静默补入默认柜型、柜数 [[operations-80](#operations-80)]。

### operations-86

给定有效及过期、跨币种和跨空间的运价，系统测试应验证按币种比选 [[operations-82](#operations-82)] 与销售草稿 [[operations-83](#operations-83)]；集成测试应核对单票指向 [[operations-84](#operations-84)] 和通知资料范围 [[operations-85](#operations-85)]。
