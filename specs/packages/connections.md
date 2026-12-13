<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# connections: 机构交接授权

## 意图

让同一部署内的分支和代理明确一条单向交接关系的双方身份、可见范围与有效期。

## 外部行为

### connections-1

当发件机构主管向指定机构发起单向交接邀请时，系统应校验本地代理、机构代码、地区、运输方式、可选共享字段与发方当地有效期，并为邀请分配独立核对码。

### connections-2

当收件机构主管核对邀请时，系统应仅向匹配代码、地区、集团关系和训练环境的机构展示公开机构信息及拟授权范围，避免提供机构搜索。

### connections-3

当收件机构接受邀请时，系统应要求录入本地代理及核验凭据，允许缩减运输方式与字段，并等待发方核准。

### connections-5

当发方主管核准实际接收机构时，系统应核对最新版本和双方身份，要求留存依据，允许两方按自身机构号查验状态与当地代理而不暴露对方内部信息。

### connections-6

当任一方终止、身份变更、代理停用、授权或邀请到期时，系统应拦截继续使用并保留历史记录。

## 验证

### connections-4

集成测试应验证指定邀请 [[connections-1](#connections-1)]、机构边界 [[connections-2](#connections-2)] 与收件方缩小范围 [[connections-3](#connections-3)]。

### connections-7

集成测试应验证双方核准和并发冲突 [[connections-5](#connections-5)] 与撤销、失效和审计 [[connections-6](#connections-6)]。
