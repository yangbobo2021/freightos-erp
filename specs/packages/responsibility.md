<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# responsibility: 在办责任与岗位交接

## 意图

当成员调岗、离开或临时代班时，帮助主管核对当前机构在办工作和独立复核人选，在不改写历史办理人的前提下交接责任。

## 外部行为

### responsibility-1

当主管查看当前机构工作分工时，系统应按成员和工作类型列出在办责任，单列停用或岗位已无法承接的责任。

### responsibility-2

当主管查看成员的在办工作时，系统应按类型、编号和当期业务资料检索原记录，保留原期限和到期情况。

### responsibility-3

当机构留有需要独立审核的账务或交接请求时，系统应保留原经办人并指出是否仍有不同的有效复核人。

### responsibility-5

当主管选择一批在办责任时，系统应仅推荐身份有效、岗位适合且具备承接条件的本机构同事，列出当前负担和分派影响。

### responsibility-6

当主管确认改派时，系统应要求理由并核对当事人、选中记录、候选条件和预览，任何一项过期均不写入改派。

### responsibility-7

当责任改派成功时，系统应保留原期限、历史证据、原经办人并记录新旧负责人、操作者和可追溯的交接清单。

### responsibility-9

当选择已纳入团队或受源业务控制的任务时，系统应将改派带回团队分派和原业务规则，禁止在岗位交接中代为审批或完成。

### responsibility-10

当管理员停用或更换成员岗位时，系统应同步接管分派责任 [[ownership-5](ownership.md#ownership-5)]，主管可继续办理原岗位交接，不自动扩大他人权限。

### responsibility-11

当经办人指定单票、任务或节点规则负责人时，系统应排除只读、停用和不适用的岗位，固定人选失效的节点任务应落实分派责任 [[ownership-2](ownership.md#ownership-2)]。

### responsibility-13

当在办任务由源业务控制时，主管应能识别换岗后不再具备下一项办理权限或不能复核本人记录的原负责人，并保留原团队目标时限。

### responsibility-14

当成员暂停接单或团队停止新分派时，不应因此抹去已有办理人的在办责任。

## 验证

### responsibility-4

集成测试应检查跨机构的分工范围 [[responsibility-1](#responsibility-1)]、在办清单与期限 [[responsibility-2](#responsibility-2)] 和独立复核缺位 [[responsibility-3](#responsibility-3)]。

### responsibility-8

系统测试应核对岗位约束与工作负荷 [[responsibility-5](#responsibility-5)]、过期和重复提交 [[responsibility-6](#responsibility-6)]、改派前后来源与期限 [[responsibility-7](#responsibility-7)]。

### responsibility-12

系统测试应验证受控任务的办理路径 [[responsibility-9](#responsibility-9)]、岗位变动后的交接 [[responsibility-10](#responsibility-10)] 和指定责任人范围 [[responsibility-11](#responsibility-11)]。

### responsibility-15

集成测试应覆盖受控订舱与独立审单换岗 [[responsibility-13](#responsibility-13)] 和停止新接单时的原责任 [[responsibility-14](#responsibility-14)]。
