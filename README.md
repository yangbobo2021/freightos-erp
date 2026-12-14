<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 港序 · Portfold

[![Portfold acceptance](https://github.com/yangbobo2021/freightos-erp/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/yangbobo2021/freightos-erp/actions/workflows/ci.yml)

从一封订舱委托到一票货的交付、收付和毛利，港序把业务证据、操作、账单、运营分析和 AI 放在同一条流程里。团队可以用简体中文或英语工作。各机构保留自己的时区、成员、客户、凭据和账目。

**当前处于商业产品开发及验收阶段。** [核对表](docs/capabilities.md)区分已关联测试、仍待验证、经营扩展和外部接入。公开的[行业参考范围](docs/benchmark.md)用于核查遗漏。自动化测试通过不能证明所有国家合规、承运人联网、会计准则适用或与其他产品等价。

## 在本机开始

使用 macOS 或 Linux，准备 Git、uv、Python 3.12 和 Node.js 22.12 以上版本（含 npm）。首次安装需联网获取锁定依赖。

```sh
git clone https://github.com/yangbobo2021/freightos-erp.git
cd freightos-erp
./scripts/setup.sh
.venv/bin/python scripts/local.py open
```

macOS 也可以双击仓库中的 `启动港序.command`。默认打开 [127.0.0.1:8126](http://127.0.0.1:8126/)。首次设置时自行创建负责人和机构。选中「同时创建独立的培训空间」会另建一套含 34 票虚构业务的机构，正式机构保持空白。

在正式机构，[开第一票](docs/workspace.md#第一票怎么开)可以从客户询价、进口预报或已确认的运输委托开始。财务和交接人员会看到各自岗位的入口。

首页的[统一收件](docs/intelligence.md#统一收件)可拖入一封邮件，先核对原文，再选择客户委托、空运或水运通知、客户报付或[供应商凭据](docs/billing.md#从邮件核对应付资料)。

在培训空间打开助手，问「本月票量按运输方式」，追问「只看空运进口」「按客户」「查看来源」。再从单票查看交接、费用和未完成事项，或在工作台按[空运询价流程](docs/intelligence.md)比较可选方案。提问只读取获授权的数据。建立方案后，确认执行、后续审批与最终业务结果分开核对。

```sh
.venv/bin/python scripts/local.py status
.venv/bin/python scripts/local.py stop
```

本机实例仅监听回环地址，默认数据文件为 `.local/portfold.sqlite3`。保管好整个工作目录，不要将本机资料、密钥、客户附件、备份或真实试单提交到仓库。[服务器开通指南](docs/deployment.md)说明如何构建锁定版本，配置 PostgreSQL、HTTPS、生产密钥、备份和人员授权。

### 在独立实例试用

```sh
.venv/bin/python scripts/local.py open --sandbox rehearsal
.venv/bin/python scripts/local.py status --sandbox rehearsal
.venv/bin/python scripts/local.py stop --sandbox rehearsal
```

默认访问 [127.0.0.1:8128](http://127.0.0.1:8128/)。顶部显示「隔离试用」和实例名。仅使用虚构资料。重新启动同名实例可以继续试单。与培训空间的区别及存储位置见[运行复核](docs/verification.md#独立试用实例)。

## 货代基本能力

| 日常工作 | 操作指南 |
| --- | --- |
| 接收委托、维护客户、形成报价 | [作业台](docs/workspace.md) · [往来单位](docs/directory.md) · [来件](docs/correspondence.md) · [批量运价](docs/ratefiles.md) · [报价](docs/offers.md) |
| 海空运进出口、主分单、装载、交接与放货 | [空运](docs/aviation.md) · [海运](docs/maritime.md) · [用箱与堆存](docs/dwell.md) · [单证](docs/dossiers.md) |
| 核对航班改期、停航、船期、换船与实船回执 | [从承运来件追到单票](docs/carrierchanges.md) |
| 公路、铁路、内河、多式联运和快递委托 | [外包提送](docs/carriage.md) · [中转](docs/hubs.md) · [报关行协作](docs/dossiers.md#与受托报关行协作) |
| 和客户、分支及代理共享经核对的资料 | [客户门户](docs/portal.md) · [补件与服务工单](docs/customer-service.md) · [通知](docs/dispatches.md) · [跨机构交接](docs/handover.md) |
| 账单复核、预提、收付、更正和对账 | [账单](docs/billing.md) · [客户付款来件](docs/billing.md#客户付款来件) · [业务账与锁账](docs/journal.md) · [币种及精度](docs/money.md) |
| 核对当期口径、适用岗位、单位和中英文问法 | [运营指标查询手册](docs/measure-catalog.md) · [业务问答](docs/questions.md) |
| 从运营变化追至原始单票，复核 AI 建议和实际结果 | [运营与经营分析](docs/metrics.md) · [智能作业台](docs/intelligence.md) |

新机构默认关闭独立经营扩展。自营车队、合同仓、场站、班轮经营、专职报关等按[业务边界](docs/scope.md)隔离。外部模型按机构授权并由用户主动调用。本地查询、匹配、比选、异常跟进和业务复核可独立运行。登记外部回执需要实际依据，准备单据不会代替对外发送、收付款或监管申报。

## 核验与开发

- [业务规格索引](specs/map.md)与[范围决策](specs/decisions/002-forwarder-scope.md)说明当前约定。
- [备份和恢复演练](docs/recovery.md)说明如何验证内容、检查计划、保护既有副本及按清单保留。
- [接手旧系统在办单票和未结账单](docs/opening.md)说明交接日、分币种控制总额、独立复核及转回。
- [本机迁入服务器](docs/relocation.md)说明如何停写、预检、保留编号、核对各机构金额并启用新库。
- [机构数据交还](docs/handback.md)说明如何限定交付范围、独立读取记录并核对原件。
- [运行复核](docs/verification.md)说明如何执行 SQLite、PostgreSQL 和浏览器检查，核对多岗位、跨机构、货物与进出口流程。
- [版本记录](https://github.com/yangbobo2021/freightos-erp/commits/main/)可用于回查业务改动。前端使用 React 与 TypeScript，后端使用 Django 与 Django REST Framework。依赖版本分别记录于 `web/package-lock.json` 和 `uv.lock`。
