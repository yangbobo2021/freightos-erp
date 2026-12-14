<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# relocation: 本机版迁入服务器

## 意图

让采用本机版的货代在已暂停、可复核的时点迁入新服务器，完整保留机构与业务控制。

## 外部行为

### relocation-1

当运维人员准备迁入服务器时，工具应只读取经校验且已暂停的本机整库快照，核实来源摘要、数据库版本和结构。

### relocation-2

当执行预检时，工具应按机构列明培训标志、单票、账款原币金额、原件和记录范围，提供与指定目标及来源绑定的确认摘要，不写入目标。

### relocation-3

当源字段、金额精度或原件无法可靠转移时，工具应指明问题并终止，禁止静默截断或变更业务。

### relocation-5

当部署方提交核对摘要和变更依据后，工具应在全新 PostgreSQL 数据库中迁入数据，禁止改写源库或覆盖任何现有数据库。

### relocation-6

当转移多个机构时，系统应保留正式及培训边界、账号和历史授权、业务关联、原件、账款、运营分析及智能复盘，排除旧会话及临时邀请。

### relocation-7

当验证迁移结果时，工具应核对逐表内容、约束、原币金额与编号连续性，未通过时不得把目标作为可用实例交付。

### relocation-8

当目标已验证时，工具应保留迁移依据与暂停状态，由运维人员核实后明确恢复并验证后续接单。

### relocation-10

当暂停发生在隔离试用环境时，工具应记录该标志并拒绝将其快照迁入正式服务。

### relocation-11

当数据库完整性检查通过但原值需要被舍入或结构化数据存在重复字段时，系统应阻止迁移并定位到表、记录和字段。

## 验证

### relocation-4

系统测试应覆盖静态快照与版本限制 [[relocation-1](#relocation-1)]、只读预检和目标绑定 [[relocation-2](#relocation-2)] 以及异常数据 [[relocation-3](#relocation-3)]。

### relocation-9

系统测试应验证确认与保护 [[relocation-5](#relocation-5)]、范围和关联 [[relocation-6](#relocation-6)]、内容与编号复核 [[relocation-7](#relocation-7)] 及重新启用后继续作业 [[relocation-8](#relocation-8)]。

### relocation-12

系统测试应核实试用边界 [[relocation-10](#relocation-10)] 及不可靠的字段转换 [[relocation-11](#relocation-11)]。
