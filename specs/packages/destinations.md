<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# destinations: 业务视图导航

## 意图

让用户从菜单、功能搜索、助手及结构化视图操作进入同一个获准的业务页面。

## 外部行为

### destinations-1

系统应以稳定的视图标识区分同一业务对象的不同入口，包括客户询价、委托收件箱和分析视图。

### destinations-2

系统应按当前机构、岗位和已启用产品提供页面、专业作业、报表与指标的可用目录，菜单与功能搜索应复用目录中的实际落点和名称。

### destinations-3

当成员要求打开页面时，模型应能从授权的标准视图中选择结构化标识，应用应通过视图操作 [[interaction-1](interaction.md#interaction-1)] 直接定位对应页面。

### destinations-4

当视图需要具体对象、目标有歧义、请求含未核实条件或目标不可用时，助手应说明待核实之处，不得擅自打开其他页面或扩大查询范围。

### destinations-5

当导航与其他问题共存时，助手应逐项保留结果，避免用打开页面替代查询、解释、审批或办理工作。

### destinations-6

当保存答复、重新使用回执或恢复视图时，系统应检查当前访问资格，保留可核对的导航结果和有限的失败依据。

### destinations-7

当通过模型规划导航时，系统应将目录外发内容限于当前获准的标准业务元数据，禁止借导航提供任意地址或引入业务写入。

### destinations-8

当用户在电脑或手机执行导航时，系统应使实际落点可见并保留连续工作所需的视图上下文，不覆盖请求发出后用户主动切换的页面。

### destinations-17

当用户进入另一个路径且新页面仍在载入时，工作区应及时退出旧页，保留用户在新路径下主动打开的机构菜单。

### destinations-12

手机端完成导航后重新展开助手时，系统应将本轮答复定位到可见区域。

### destinations-14

当成员用完整菜单名称加上页面后缀指定目标时，系统应保留该菜单入口，防止由其他对象生成的别名覆盖该入口。

### destinations-15

当多个入口共用名称时，助手提供的带类别名称应可用于再次指定对应的入口。

### destinations-16

系统应为人事、现场专岗和客户门户保留各自授权的入口，并在这些入口隔离员工助手。

## 内部行为

### destinations-9

系统应自动核对业务路由、视图注册和模块可发现性，对未分类入口、重复标识、无实际页面的入口或授权范围不一致报告错误。

## 验证

### destinations-10

集成测试应核对入口区别 [[destinations-1](#destinations-1)]、角色与产品范围 [[destinations-2](#destinations-2)]、结构化导航 [[destinations-3](#destinations-3)]、目录完整性 [[destinations-9](#destinations-9)]、授权变更 [[destinations-6](#destinations-6)]、菜单后缀 [[destinations-14](#destinations-14)] 和同名选择 [[destinations-15](#destinations-15)]。

### destinations-11

系统测试应核对未能确认目标 [[destinations-4](#destinations-4)]、混合要求 [[destinations-5](#destinations-5)]、外发与业务写入边界 [[destinations-7](#destinations-7)]、双端实际定位和接管 [[destinations-8](#destinations-8)]、重新展开后的可见性 [[destinations-12](#destinations-12)] 和页面延迟载入时的机构菜单 [[destinations-17](#destinations-17)]。

### destinations-13

系统测试应在持续集成中逐一载入注册的员工端入口并与授权目录 [[destinations-2](#destinations-2)] 对账，核对视图操作 [[destinations-3](#destinations-3)]、实际浏览器结果、记录选择 [[destinations-4](#destinations-4)] 和单独授权的入口 [[destinations-16](#destinations-16)]。
