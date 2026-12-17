<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- SPDX-FileCopyrightText: 2026 SubLang International <https://sublang.ai> -->
<!-- spex-i18n-source: map.md sha256-5dbf6d5bf1f09c74f8bf71209986eca460723957c6861f0a73654b88d9e522d9 -->

# 规约地图

用于快速定位决策和规约包的索引。
规约条目是事实来源。
开发过程中，代码可能与规约暂时不一致。

## 编写和审阅规约

在编写、修改或审阅 DR、IR 或条目前，先了解 [`meta.md`](meta.md) 中的规则。

## 目录结构

```text
decisions/    决策记录（DRs）
intents/      意图记录（IRs）
packages/     规约包（每包一个文件）
map.md        本索引
meta.md       规约的规约
```

## 决策

| ID | 文件 | 摘要 |
| --- | --- | --- |
| [DR-000](decisions/000-spec-structure-format.md) | 000-spec-structure-format.md | 规约结构、格式和命名约定 |
| [DR-001](decisions/001-workspaces.md) | 001-workspaces.md | 工作空间与人工授权边界 |
| [DR-002](decisions/002-forwarder-scope.md) | 002-forwarder-scope.md | 货代基本能力与经营扩展分离 |
| [DR-003](decisions/003-native-work.md) | 003-native-work.md | 货代业务内核与跨端协作 |
| [DR-004](decisions/004-model-authorization.md) | 004-model-authorization.md | 按服务商授权的助手 |
| [DR-005](decisions/005-assistant-context.md) | 005-assistant-context.md | 按轮核实上下文和工具结果 |
| [DR-006](decisions/006-enquiry-desk.md) | 006-enquiry-desk.md | 从来询到成交的同一份需求 |
| [DR-007](decisions/007-grounded-assistant.md) | 007-grounded-assistant.md | 按问题选择依据 |
| [DR-008](decisions/008-capability-dialogue.md) | 008-capability-dialogue.md | 由目标和业务能力组织对话 |
| [DR-009](decisions/009-continuous-ownership.md) | 在办事项始终由一人负责推进 |
| [DR-010](decisions/010-view-directory.md) | 010-view-directory.md | 统一视图标识和授权导航 |

## 规约包

| 文件 | 摘要 |
| --- | --- |
| [git.md](packages/git.md) | 提交信息格式和 AI 共同作者 trailers |
| [licensing.md](packages/licensing.md) | SPDX 头要求与验证检查 |
| [operations.md](packages/operations.md) | 海运出口协作与结算 |
| [network.md](packages/network.md) | 跨国组织与岗位 |
| [movement.md](packages/movement.md) | 多式联运与货物明细 |
| [coverage.md](packages/coverage.md) | 能力清单与证据 |
| [decisions.md](packages/decisions.md) | 智能作业与反馈 |
| [aviation.md](packages/aviation.md) | 空运作业 |
| [boards.md](packages/boards.md) | 专业业务与授权动作 |
| [supply.md](packages/supply.md) | 采购销售与供需协同 |
| [allotments.md](packages/allotments.md) | 承运合同与协议配额 |
| [maritime.md](packages/maritime.md) | 海运订舱、装运与提单 |
| [dossiers.md](packages/dossiers.md) | 交单与贸易证明 |
| [money.md](packages/money.md) | 金额精度与分摊 |
| [dwell.md](packages/dwell.md) | 用箱与堆存计费 |
| [sailings.md](packages/sailings.md) | 班轮航次与配舱 |
| [agency.md](packages/agency.md) | 船代收支与结算 |
| [hubs.md](packages/hubs.md) | 联运枢纽与分拨交接 |
| [sharing.md](packages/sharing.md) | 枢纽定价与分润 |
| [continuity.md](packages/continuity.md) | 部署与回归验证 |
| [controls.md](packages/controls.md) | 受限方与贸易复核 |
| [tariff.md](packages/tariff.md) | 跨国商品归类 |
| [entries.md](packages/entries.md) | 进出口申报 |
| [exchange.md](packages/exchange.md) | 汇率与换算 |
| [duties.md](packages/duties.md) | 估价与到岸成本 |
| [excise.md](packages/excise.md) | 消费税运输及申报 |
| [borders.md](packages/borders.md) | 区域关务与申报交接 |
| [cds.md](packages/cds.md) | 英国关务接口 |
| [advance.md](packages/advance.md) | 预报与舱单 |
| [lowvalue.md](packages/lowvalue.md) | 电商低值批量申报 |
| [transit.md](packages/transit.md) | 转关过境与担保核销 |
| [ncts.md](packages/ncts.md) | 英国 NCTS 过境通信 |
| [bonded.md](packages/bonded.md) | 保税仓与自贸区 |
| [inventory.md](packages/inventory.md) | 多货主库存及流水 |
| [receiving.md](packages/receiving.md) | 进仓预报、实收与智能上架 |
| [stockflow.md](packages/stockflow.md) | 库内移位、冻结与召回 |
| [custody.md](packages/custody.md) | 仓间调拨和监管交接 |
| [relay.md](packages/relay.md) | 中转仓与渐进装载 |
| [outbound.md](packages/outbound.md) | 出货指令与可承诺库存 |
| [waves.md](packages/waves.md) | 波次拣选与扫码复核 |
| [cartons.md](packages/cartons.md) | 尺寸约束与分箱建议 |
| [outward.md](packages/outward.md) | 包装实绩、放行与出库 |
| [restock.md](packages/restock.md) | 越库直转与拣选位补货 |
| [counts.md](packages/counts.md) | 循环盘点与独立审核 |
| [kitting.md](packages/kitting.md) | 物料清单、仓内加工与衍生召回 |
| [returns.md](packages/returns.md) | 退换货授权、分级与核对 |
| [rent.md](packages/rent.md) | 仓租、作业费与独立往来 |
| [devices.md](packages/devices.md) | 手持作业与设备交接 |
| [fleet.md](packages/fleet.md) | 公路车队、资质与维保 |
| [shifts.md](packages/shifts.md) | 司机排班与工时 |
| [cartage.md](packages/cartage.md) | 陆侧委托、地点与交接 |
| [roadintake.md](packages/roadintake.md) | 智能取送受理与批量导入 |
| [routing.md](packages/routing.md) | 有向路段与智能配车 |
| [trips.md](packages/trips.md) | 派车与逐站交接 |
| [roadproof.md](packages/roadproof.md) | 回执与签收证据 |
| [roadissues.md](packages/roadissues.md) | 交接异常、重投与回送 |
| [field.md](packages/field.md) | 运次通讯与前台定位 |
| [driverkit.md](packages/driverkit.md) | 司机离线记录与补传 |
| [hauling.md](packages/hauling.md) | 公路合同价与运次计价 |
| [roadbills.md](packages/roadbills.md) | 公路结算、异议与证据变更 |
| [driverpay.md](packages/driverpay.md) | 签约司机对账 |
| [energy.md](packages/energy.md) | 车队能源账单与实绩核对 |
| [railcards.md](packages/railcards.md) | 铁路场站和车辆档案 |
| [railruns.md](packages/railruns.md) | 班列与调车 |
| [railorders.md](packages/railorders.md) | 铁路委托与分批 |
| [railpaths.md](packages/railpaths.md) | 铁路路径与分段配载 |
| [railnotes.md](packages/railnotes.md) | 铁路运单 |
| [railops.md](packages/railops.md) | 班列实绩与交接 |
| [railreceipts.md](packages/railreceipts.md) | 铁路实收与提货 |
| [railrecovery.md](packages/railrecovery.md) | 铁路运行中断与改配 |
| [railtel.md](packages/railtel.md) | 欧洲铁路信息交换 |
| [railx12.md](packages/railx12.md) | 北美铁路托运指令与回执 |
| [railexchange.md](packages/railexchange.md) | 中国与国际铁路电子单证交接 |
| [railecn.md](packages/railecn.md) | 电子共同运单 ECN |
| [railstays.md](packages/railstays.md) | 铁路站内占用与交还 |
| [railclock.md](packages/railclock.md) | 铁路在站计费时钟 |
| [railbills.md](packages/railbills.md) | 铁路站点结算 |
| [riverfleet.md](packages/riverfleet.md) | 内河码头与船驳组合 |
| [rivercalls.md](packages/rivercalls.md) | 驳运时窗与航次排程 |
| [riverorders.md](packages/riverorders.md) | 内河委托与分批 |
| [riverloads.md](packages/riverloads.md) | 内河逐段配载与转驳 |
| [riveralerts.md](packages/riveralerts.md) | 内河箱务授权与预报 |
| [rivermoves.md](packages/rivermoves.md) | 驳运实绩与签收 |
| [riverchanges.md](packages/riverchanges.md) | 晚靠与改泊 |
| [riverrescue.md](packages/riverrescue.md) | 驳运甩载与改配 |
| [riverclaims.md](packages/riverclaims.md) | 驳运货差与索赔 |
| [rivereri.md](packages/rivereri.md) | 欧洲内河电子报告 |
| [yards.md](packages/yards.md) | 场站与堆场资源 |
| [yardbooking.md](packages/yardbooking.md) | 场站联动预约 |
| [yardgate.md](packages/yardgate.md) | 现场队列与过磅 |
| [scope.md](packages/scope.md) | 货代基本能力边界 |
| [billing.md](packages/billing.md) | 货代账单 |
| [settlement.md](packages/settlement.md) | 收付与账单更正 |
| [payables.md](packages/payables.md) | 供应商账单识别与匹配 |
| [accruals.md](packages/accruals.md) | 成本预提与清理 |
| [funds.md](packages/funds.md) | 付款申请和预收预付 |
| [statements.md](packages/statements.md) | 期间对账与账龄追溯 |
| [creditcontrol.md](packages/creditcontrol.md) | 客户授信与单票例外 |
| [collection.md](packages/collection.md) | 应收跟进与承诺核验 |
| [cashflow.md](packages/cashflow.md) | 收付预测 |
| [metrics.md](packages/metrics.md) | 货代运营分析 |
| [profit.md](packages/profit.md) | 客户盈利与账龄分析 |
| [saved.md](packages/saved.md) | 常用分析与工作簿 |
| [creditnotes.md](packages/creditnotes.md) | 供应商贷项识别与核销 |
| [finder.md](packages/finder.md) | 货代全局查找 |
| [agenda.md](packages/agenda.md) | 按岗位处理业务 |
| [routingdesk.md](packages/routingdesk.md) | 业务团队与任务分派 |
| [directory.md](packages/directory.md) | 往来单位、网点与常用货品 |
| [rfq.md](packages/rfq.md) | 客户询价工作台 |
| [pipeline.md](packages/pipeline.md) | 运输需求与销售机会 |
| [care.md](packages/care.md) | 客户服务与追加作业 |
| [correspondence.md](packages/correspondence.md) | 询价往来与补件 |
| [offers.md](packages/offers.md) | 客户报价与履约追踪 |
| [airservice.md](packages/airservice.md) | 空运分批时效与承诺 |
| [airmatch.md](packages/airmatch.md) | 空运配舱与建档 |
| [airadvice.md](packages/airadvice.md) | 空运预报与外部订舱 |
| [station.md](packages/station.md) | 空运外包地勤交接 |
| [airprogress.md](packages/airprogress.md) | 航空档案与整票进度 |
| [oceanadvice.md](packages/oceanadvice.md) | 海运代理预报与接载 |
| [seaprogress.md](packages/seaprogress.md) | 海运整票进度与实船动态 |
| [porttime.md](packages/porttime.md) | 目的港作业分析 |
| [seacollection.md](packages/seacollection.md) | 提离与受监管转场 |
| [seaassembly.md](packages/seaassembly.md) | 从委托生成海运预配 |
| [sailingchange.md](packages/sailingchange.md) | 船名航次变更和影响核对 |
| [seajobs.md](packages/seajobs.md) | 海运单票作业与提醒 |
| [carriage.md](packages/carriage.md) | 外包提送与分段交接 |
| [carriercost.md](packages/carriercost.md) | 承运比价与应付核对 |
| [carriermetrics.md](packages/carriermetrics.md) | 承运商履约与成本分析 |
| [brokerage.md](packages/brokerage.md) | 受托报关与放行核对 |
| [dispatches.md](packages/dispatches.md) | 客户与代理通知 |
| [portal.md](packages/portal.md) | 客户门户授权 |
| [tracking.md](packages/tracking.md) | 货主追踪与异常 |
| [delivery.md](packages/delivery.md) | 门户通知和逐件交单 |
| [submissions.md](packages/submissions.md) | 客户补件与收件 |
| [clientrates.md](packages/clientrates.md) | 客户专属价与运费试算 |
| [inquiries.md](packages/inquiries.md) | 客户询价与资料核实 |
| [clientquotes.md](packages/clientquotes.md) | 门户报价与回执 |
| [clientbooking.md](packages/clientbooking.md) | 客户订舱委托 |
| [clientpacking.md](packages/clientpacking.md) | 装载方案与包件标签 |
| [clientservices.md](packages/clientservices.md) | 客户自助服务和追加费用 |
| [clientbills.md](packages/clientbills.md) | 客户账单与异议 |
| [clientstatements.md](packages/clientstatements.md) | 期间对账与客户回执 |
| [remitnotice.md](packages/remitnotice.md) | 客户付款通知与回款核验 |
| [clienthome.md](packages/clienthome.md) | 客户首页与快捷办理 |
| [connections.md](packages/connections.md) | 机构交接授权 |
| [transfers.md](packages/transfers.md) | 交接发布与版本 |
| [receipts.md](packages/receipts.md) | 机构交接收件核对 |
| [airtransfer.md](packages/airtransfer.md) | 跨机构空运预报 |
| [oceantransfer.md](packages/oceantransfer.md) | 跨机构海运预报 |
| [officefiles.md](packages/officefiles.md) | 跨机构文件与节点回执 |
| [officequeue.md](packages/officequeue.md) | 交接待办与关联查询 |
| [results.md](packages/results.md) | 建议成效与业务凭据 |
| [effectiveness.md](packages/effectiveness.md) | 智能建议成效分析 |
| [learning.md](packages/learning.md) | 客户偏好与履约反馈 |
| [referrals.md](packages/referrals.md) | 智能方案的跨岗位处理 |
| [impact.md](packages/impact.md) | 变化影响与后续决策 |
| [billplans.md](packages/billplans.md) | 账单研判与收付行动 |
| [questions.md](packages/questions.md) | 带业务依据的连续问答 |
| [suites.md](packages/suites.md) | 独立验证货代产品 |
| [language.md](packages/language.md) | 工作语言与录入校验 |
| [closeout.md](packages/closeout.md) | 签收后结案核对 |
| [journal.md](packages/journal.md) | 货代业务账与期间复核 |
| [loadsheet.md](packages/loadsheet.md) | 装箱资料识别与转入 |
| [tracequery.md](packages/tracequery.md) | 按运输凭据追问单票 |
| [firstwork.md](packages/firstwork.md) | 按岗位开始首票业务 |
| [readiness.md](packages/readiness.md) | 运输节点预查 |
| [jobresults.md](packages/jobresults.md) | 单票履约与经营结果 |
| [entry.md](packages/entry.md) | 业务表单与键盘录入 |
| [reading.md](packages/reading.md) | 委托识别与逐项复核 |
| [provenance.md](packages/provenance.md) | 模型取值与人工裁决 |
| [recovery.md](packages/recovery.md) | 实例备份与恢复 |
| [retention.md](packages/retention.md) | 备份计划与保留 |
| [sandbox.md](packages/sandbox.md) | 独立验证环境 |
| [handback.md](packages/handback.md) | 机构数据交还 |
| [departure.md](packages/departure.md) | 实例暂停与退出 |
| [relocation.md](packages/relocation.md) | 本机版迁入服务器 |
| [deployment.md](packages/deployment.md) | 服务器安装与启用 |
| [opening.md](packages/opening.md) | 在途业务与期初往来 |
| [ownership.md](packages/ownership.md) | 连续责任和停留时间 |
| [responsibility.md](packages/responsibility.md) | 在办责任与岗位交接 |
| [scan.md](packages/scan.md) | 扫描凭据与识别核对 |
| [receivables.md](packages/receivables.md) | 按期批量制单 |
| [billflow.md](packages/billflow.md) | 签收与应收开立 |
| [prebill.md](packages/prebill.md) | 签收后制单建议 |
| [feecheck.md](packages/feecheck.md) | 签收后计费完整性 |
| [crosspay.md](packages/crosspay.md) | 跨币种收付核销 |
| [carrierchanges.md](packages/carrierchanges.md) | 承运改期来件 |
| [flightrecovery.md](packages/flightrecovery.md) | 联合改配 |
| [sharedcost.md](packages/sharedcost.md) | 集运费用分摊 |
| [branches.md](packages/branches.md) | 分支经营对照 |
| [ratefiles.md](packages/ratefiles.md) | 运价文件与试算 |
| [recall.md](packages/recall.md) | 历史委托与逐项复核 |
| [aircharges.md](packages/aircharges.md) | 航空运单费用核对 |
| [forwardbook.md](packages/forwardbook.md) | 待履行海运订舱与历史依据 |
| [portbill.md](packages/portbill.md) | 美国港区用箱账单核对 |
| [airproof.md](packages/airproof.md) | 航空资质材料交接 |
| [consignments.md](packages/consignments.md) | 特殊货物资料与交单 |
| [allocation.md](packages/allocation.md) | 多票承运选择与配额复盘 |
| [contractcost.md](packages/contractcost.md) | 合同采购与供应商账单核对 |
| [shortdelivery.md](packages/shortdelivery.md) | 短少与经核准的交付范围 |
| [navigation.md](packages/navigation.md) | 岗位导航 |
| [airtrace.md](packages/airtrace.md) | 空运逐票交接追溯 |
| [arrivalterms.md](packages/arrivalterms.md) | 单票到达要求与原始依据 |
| [servicereview.md](packages/servicereview.md) | 从运营分析确认逐票跟进 |
| [marginreview.md](packages/marginreview.md) | 从成交报价核对单票毛利变化 |
| [carrierproof.md](packages/carrierproof.md) | 从承运来件核对实船回执 |
| [remitmail.md](packages/remitmail.md) | 从付款来件核对应收账单 |
| [triage.md](packages/triage.md) | 按原件和岗位分办来件 |
| [podmail.md](packages/podmail.md) | 从签收来件确认交接 |
| [modeluse.md](packages/modeluse.md) | 外部模型调用核对 |
| [layers.md](packages/layers.md) | 模块边界与自动核对 |
| [semantics.md](packages/semantics.md) | 货代语义目录 |
| [evidence.md](packages/evidence.md) | 业务事实、原件与处置 |
| [actions.md](packages/actions.md) | 业务动作与确认 |
| [threads.md](packages/threads.md) | 持续对话与岗位交接 |
| [interaction.md](packages/interaction.md) | 视图指令与人工接管 |
| [destinations.md](packages/destinations.md) | 业务视图导航 |
| [companion.md](packages/companion.md) | 桌面助手与手机工作模式 |
| [explore.md](packages/explore.md) | 跨对象业务查询与计算 |
| [views.md](packages/views.md) | 动态业务视图与团队共享 |
| [quality.md](packages/quality.md) | AI 质量回归和每票投入 |
| [concepts.md](packages/concepts.md) | 企业业务口径和指标 |
| [dialogue.md](packages/dialogue.md) | 助手接入与首次对话 |
| [agent.md](packages/agent.md) | 助手上下文、工具与连续工作安排 |
| [capabilities.md](packages/capabilities.md) | 业务能力发现和逐项回答 |
| [guidance.md](packages/guidance.md) | 助手业务解释与分项核实 |
