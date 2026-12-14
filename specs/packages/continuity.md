<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# continuity: 部署与回归验证

## 意图

在业务模块增加后持续验证新库、升级、恢复及多岗位实际使用的可重复性。

## 外部行为

### continuity-1

当维护者运行完整验证时，系统应分别从迁移建立独立的 SQLite 与 PostgreSQL 测试库，验证并发、真实页面、部署检查和本地生命周期。

### continuity-2

当维护者选择日常快速测试时，系统应仅在隔离测试库按当前模型建表，不得改变部署迁移或从运行环境读取业务数据。

### continuity-4

当维护者执行恢复演练时，系统应对比所有持久化业务表，另行验证临时访问凭证失效、原件一致、损坏拒绝与不覆盖既有数据。

### continuity-6

当新实例尚未应用任何货代迁移时，安装流程应按受版本控制的历史定义直接建立等价完整结构，避免为每次旧版变更反复重建空表。

### continuity-7

当旧库已应用部分或全部历史迁移时，升级流程应保留既有路径和必要数据转换，禁止用新装逻辑重建已存在的业务表。

### continuity-8

当维护者复核安装时，工具应检查结构、约束、索引和升级后持久化业务记录，并报告建库时间。

## 验证

### continuity-3

系统测试应验证完整路径 [[continuity-1](#continuity-1)] 和显式的快速路径 [[continuity-2](#continuity-2)]。

### continuity-5

系统测试应核验两个数据库的恢复演练 [[continuity-4](#continuity-4)]。

### continuity-9

系统测试应核对新建实例 [[continuity-6](#continuity-6)]、旧数据转换与重复升级 [[continuity-7](#continuity-7)] 及两种数据库的结构验证 [[continuity-8](#continuity-8)]。
