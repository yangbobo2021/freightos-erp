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

## 验证

### continuity-3

系统测试应验证完整路径 [[continuity-1](#continuity-1)] 和显式的快速路径 [[continuity-2](#continuity-2)]。

### continuity-5

系统测试应核验两个数据库的恢复演练 [[continuity-4](#continuity-4)]。
