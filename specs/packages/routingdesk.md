<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# routingdesk: 业务团队与任务分派

## 意图

让主管在货代职责内按工作负荷和时限分派事务，持续核对实际服务表现。

## 外部行为

### routingdesk-1

当主管设置业务团队时，应能按运输方式、进出口方向、货类和任务类型指定适用范围、普通和紧急任务的处理目标以及成员并行上限。

### routingdesk-2

当主管指定停接日期、暂停成员或停止团队新分派时，应保留在办任务与历史目标，人员停用或岗位失效后不得再建议派给该成员。

### routingdesk-3

当主管为业务节点规则指定团队时，系统应将匹配范围的任务送入对应队列，只有明确启用自动分派的规则才可直接选人，无人可接时由值班人负责分派 [[ownership-2](ownership.md#ownership-2)]。

### routingdesk-5

当主管选择未完成任务请系统建议经办人时，系统应按客户和运输资料、岗位权限、可接数量、时限和本公司的可比办理历史列出候选、依据与排除原因。

### routingdesk-6

当用户批量规划时，系统应在每次建议和人工调整后重新估计剩余可接数量，禁止将受控任务分给无权办理对应业务的人员。

### routingdesk-7

当主管确认分派时，系统应复核记录、候选条件和工作量，拒绝失效方案，成批写入拟接手人和决策依据，改选或改派须说明理由，接手前保留当前责任 [[ownership-6](ownership.md#ownership-6)]。

### routingdesk-9

当本人接手任务时，系统应记录实际响应时间，已有承诺时限在改派后不得重置以掩盖超时。

### routingdesk-10

当受控任务完成时，系统应从源业务取得完结状态，禁止通过分派入口提前完成或越权修改源对象。

### routingdesk-11

当主管查看团队处理表现时，系统应区分已分派、已接手、完成、超时及改派，按原始服务时限、实际经过时间和有效样本统计目标达成，提供明细回查。

### routingdesk-13

当主管变更或新建团队后进入分派队列时，系统应等最新团队及选择条件就绪后再提供可选任务，不可使用前一个团队或筛选范围的任务。

## 验证

### routingdesk-4

集成测试应核验团队范围和时限 [[routingdesk-1](#routingdesk-1)]、成员变动及旧记录 [[routingdesk-2](#routingdesk-2)]、节点触发与缺位兜底 [[routingdesk-3](#routingdesk-3)]。

### routingdesk-8

集成测试应验证可解释候选与样本限制 [[routingdesk-5](#routingdesk-5)]、批内容量与受控权限 [[routingdesk-6](#routingdesk-6)]、版本重算、改派及并发冲突 [[routingdesk-7](#routingdesk-7)]。

### routingdesk-12

系统测试应验证接手和时限沿用 [[routingdesk-9](#routingdesk-9)]、受控完成 [[routingdesk-10](#routingdesk-10)]、历史处理时长及明细 [[routingdesk-11](#routingdesk-11)]。
### routingdesk-14

系统测试应在已有多个团队且队列延迟返回时核实任务选择范围 [[routingdesk-13](#routingdesk-13)]。
