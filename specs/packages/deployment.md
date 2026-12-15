<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# deployment: 服务器安装与启用

## 意图

让小型货代团队从指定发布版本在独立 Linux 主机开通业务，验证真正使用的数据库、页面和恢复路径。

## 外部行为

### deployment-1

当部署人员准备新实例时，工具应生成独立的数据库、应用和维护凭据，保留既有配置且不将凭据或业务资料加入构建。

### deployment-2

当构建指定版本时，工具应从已锁定的依赖和受控源文件生成服务器镜像，用非特权用户提供服务。

### deployment-3

当首次上线时，部署应只对外提供经 HTTPS 保护的网页和接口，禁止直接从网页创建首个管理员。

### deployment-5

当创建或升级实例时，维护人员应独立执行迁移并明确授权日常服务使用指定业务数据库。

### deployment-6

当启用日常服务时，服务应检查结构和运行状态，日常应用账号不得拥有建库或建表权限。

### deployment-7

当组织使用服务器时，用户应能通过受保护的浏览器登录、接单和复核业务，相关资料应在重启后保持可用。

### deployment-9

当运维人员切换版本或数据库时，应能保留原有配置与数据，独立验证新目标后再切换。

### deployment-10

当服务器退出或恢复业务时，维护工具应能校验备份、恢复到独立库、拒绝使用未启用的实例并在获准后恢复办理。

### deployment-12

当授权人员通过交互式命令初始化服务器时，工具应默认仅建立正式机构，允许明确选择另建独立培训空间。

### deployment-14

当服务器选择外部模型时，部署工具应只向日常应用挂载匹配服务商的可选凭据，保留既有配置的原接收方并默认将智谱标准服务限制在培训空间。

## 验证

### deployment-4

系统测试应检查配置隔离 [[deployment-1](#deployment-1)]、镜像来源及身份 [[deployment-2](#deployment-2)]、可信的本机 HTTPS 访问和开通流程 [[deployment-3](#deployment-3)]。

### deployment-8

系统测试应演练建库和授权 [[deployment-5](#deployment-5)]、运行状态与权限 [[deployment-6](#deployment-6)]、实际浏览器办理和重启 [[deployment-7](#deployment-7)]。

### deployment-11

系统测试应覆盖数据库切换 [[deployment-9](#deployment-9)] 和独立恢复至继续作业 [[deployment-10](#deployment-10)]。

### deployment-13

系统测试应验证默认开通、额外开通培训空间、正式空间空白以及重复开通拒绝 [[deployment-12](#deployment-12)]。

### deployment-15

系统测试应使用独立实例核对原有服务商、智谱测试与正式范围、应用镜像实际读取的模拟凭据和无效配置 [[deployment-14](#deployment-14)]。
