<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 运营指标查询手册

在[运营分析](metrics.md)选择报表，或在[业务问答](questions.md)输入「报表名 · 指标名」。例如「准点与停留 · 未交付结案票数」或 `Service & dwell · Jobs closed without delivery`。查询特定期间可另行指定日期口径。

目录由实际报表生成。**粗体**标出默认日期、分组和指标。表中「—」表示数字没有额外单位。角色可用范围以相应公司的当前授权为准。

## 目录

共 24 张报表、457 个指标。[查询测试](../ops/tests/test_catalog.py)按每张表中最长的选项列表轮换，共 508 次选取，并逐项核对 914 个中英文全称。这里只列出检查规模。运行结果见对应版本的验收记录。

| 报表 | Report | 指标数 | 日期选项 | 分组选项 |
| --- | --- | --- | --- | --- |
| [货量与流向](#volume) | Volume & lanes | 16 | 6 | 15 |
| [准点与停留](#service) | Service & dwell | 22 | 6 | 15 |
| [待办与异常](#tasks) | Tasks & exceptions | 14 | 3 | 13 |
| [客户服务工单](#cases) | Customer service cases | 21 | 3 | 15 |
| [报价转化](#quotes) | Quote conversion | 21 | 5 | 15 |
| [业务毛利](#profit) | Job profitability | 25 | 6 | 16 |
| [费用核销与差异](#costs) | Charge reconciliation | 19 | 3 | 23 |
| [签收与应收开立](#billflow) | Delivery to billing | 25 | 6 | 24 |
| [签收后计费核对](#feecheck) | Billing after delivery | 16 | 4 | 18 |
| [账款发生与收付](#postings) | Billing and settlement activity | 30 | 1 | 22 |
| [应收账龄](#aging) | AR aging | 9 | 1 | 23 |
| [应付账龄](#payable_age) | AP aging | 9 | 1 | 23 |
| [空运订舱](#air) | Air bookings | 21 | 3 | 11 |
| [航司与航班](#flights) | Airline activity | 20 | 4 | 13 |
| [海运订舱](#ocean) | Sea bookings | 23 | 2 | 19 |
| [待履行订舱](#forward) | Forward book | 19 | 1 | 17 |
| [海运和内河船期表现](#sailings) | Sea and river schedule reliability | 16 | 6 | 17 |
| [到港作业](#porttime) | Port handling | 10 | 6 | 15 |
| [承运履约](#carriage) | Carrier performance | 18 | 5 | 19 |
| [承运成本](#carriercost) | Carrier costs | 12 | 7 | 22 |
| [合同采购核对](#contractcost) | Contract purchases | 21 | 3 | 21 |
| [建议成效](#advice) | Decision outcomes | 40 | 3 | 15 |
| [收件分办](#intake) | Intake decisions | 23 | 1 | 8 |
| [模型调用](#modeluse) | Model requests | 7 | 1 | 5 |

> 百分比与均值按原始样本汇总。无可用分母时留空。请结合日期口径、样本数和核对明细判断结果。

## volume

**货量与流向 · Volume & lanes**

未取消的单票。件重体积按单票已填数据统计，未填项另列。实箱与集运按每个统计范围独立去重。

可查看的岗位包括管理员、主管、操作、销售、财务、只读、定价、客服、关务、仓储、运输调度、会计、审计。

按**建单日**、最新计划离港日、最新计划抵港日、实际离港日、实际抵港日、签收日选取日期。

可按**运输方式**、业务方向、货类、客户、承运人、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **票量** | Jobs | — | 按行计数 | `jobs` |  |
| 总件数 | Packages | — | 有记录才合计 | `pieces` |  |
| 毛重 | Gross weight | kg | 有记录才合计 | `kg` |  |
| 体积 | Volume | m³ | 有记录才合计 | `cbm` |  |
| 计划箱量 | Planned containers | — | 合计 | `planned` | 只计集装箱型的计划数量。 |
| 计划标准箱 | Planned TEU | TEU | 合计 | `teu` | 20 英尺计 1，40 英尺计 2，45 英尺计 2.25。 |
| 登记实箱 | Registered boxes | — | 去重计数 | `actual` | 整箱登记与已装入的拼箱。同一拼箱涉及多票时，分组不可直接相加。 |
| 集运数 | Consolidations | — | 去重计数 | `masters` |  |
| 客户数 | Customers | — | 去重计数 | `accounts` |  |
| 直单票数 | Direct jobs | — | 合计 | `direct` |  |
| 已离港 | Departed | — | 合计 | `departed` |  |
| 已签收 | Delivered | — | 合计 | `delivered` |  |
| 件重资料完整率 | Measurement coverage | % | 满足条件的样本占比 | `complete` | 件数、毛重、体积均已填的单票占比。 |
| 缺件数 | No package count | — | 合计 | `missing_pieces` |  |
| 缺毛重 | No weight | — | 合计 | `missing_kg` |  |
| 缺体积 | No volume | — | 合计 | `missing_cbm` |  |

[返回目录](#目录)

## service

**准点与停留 · Service & dwell**

按单票比较全程节点与计划。原计划取最初集运日期，空运建档后以全量确认的最后一批为最新计划。缺少实际或对应计划时不计其准点率。

可查看的岗位包括管理员、主管、操作、销售、财务、只读、定价、客服、关务、仓储、运输调度、会计、审计。

按**最新计划抵港日**、建单日、最新计划离港日、实际离港日、实际抵港日、签收日选取日期。

可按运输方式、业务方向、货类、客户、**承运人**、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 票量 | Jobs | — | 按行计数 | `jobs` |  |
| **抵港准点率** | On-time arrivals | % | 满足条件的样本占比 | `eta_hit` | 实际抵港不晚于原计划。 |
| 离港准点率 | On-time departures | % | 满足条件的样本占比 | `etd_hit` | 实际离港不晚于原计划。 |
| 最新计划抵港准点率 | On time vs latest ETA | % | 满足条件的样本占比 | `current_eta_hit` |  |
| 最新计划离港准点率 | On time vs latest ETD | % | 满足条件的样本占比 | `current_etd_hit` |  |
| 平均抵港延误 | Mean arrival delay | 天 / days | 平均值 | `arr_delay` | 准点计零天，按原计划。 |
| 平均离港延误 | Mean departure delay | 天 / days | 平均值 | `dep_delay` | 准点计零天，按原计划。 |
| 抵港逾期待登记 | Arrival overdue | — | 合计 | `missing_arr` |  |
| 离港逾期待登记 | Departure overdue | — | 合计 | `missing_dep` |  |
| 曾改期 | Rescheduled | — | 合计 | `changed` |  |
| 未关联集运 | No consolidation | — | 合计 | `no_plan` |  |
| 整票计划待确认 | Plan pending confirmation | — | 合计 | `pending_plan` |  |
| 已签收 | Delivered | — | 合计 | `delivered` |  |
| 抵港至签收 | Arrival to delivery | 天 / days | 平均值 | `dwell` |  |
| 交付件数待核票数 | Delivery quantity pending | — | 合计 | `delivery_review` | 存在短少核对单，尚未独立核准。 |
| 未交付结案票数 | Jobs closed without delivery | — | 合计 | `undelivered` | 所选单票当前已核准未交付结案，不计入待签收、签收或核准减量。 |
| 核准减量票数 | Jobs reduced | — | 合计 | `reduced` | 客户同意且已核准的交付件数小于原委托，包含已签收。 |
| 核准减量件数 | Approved reduction | 件 / pcs | 合计 | `shortfall` | 逐票按原委托减核准交付量，不用其他货物的溢收抵销。 |
| 实际签收件数 | Signed pieces | 件 / pcs | 有记录才合计 | `signed_pieces` | 仅计已签收且有完整末端凭单件数的单票，不以原订量推算。 |
| 缺签收件数票数 | Jobs without signed quantity | — | 合计 | `unquantified` | 有签收日期，但未留完整签收件数。 |
| 已抵未签收 | Arrived, undelivered | — | 合计 | `awaiting` | 仅计仍待签收的单票，不含未交付结案。 |
| 仍待签收天数 | Days awaiting delivery | 天 / days | 平均值 | `open_dwell` | 抵达后至今天，尚待签收，不含未交付结案。 |

[返回目录](#目录)

## tasks

**待办与异常 · Tasks & exceptions**

以可见任务为单位，含人工和系统任务。在办任务按当前责任人归集。采用更早的团队时限与业务到期日，按当前状态统计。取消、被替代的任务不计入完成率及办理时长。

可查看的岗位包括管理员、主管、操作、销售、财务、只读、定价、客服、关务、仓储、运输调度、会计、审计。

按**到期日**、创建日、完成日选取日期。

可按**负责人**、经办团队、类别、状态、优先级、运输方式、业务方向、客户、线路、起运地、目的地、起运国家或地区、目的国家或地区分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 任务数 | Tasks | — | 按行计数 | `tasks` |  |
| 未完成 | Open | — | 合计 | `pending` |  |
| **已逾期** | Overdue | — | 合计 | `overdue` |  |
| 未完成紧急项 | Urgent open | — | 合计 | `urgent` |  |
| 待指定经办人 | Awaiting assignment | — | 合计 | `unassigned` |  |
| 原负责人停用 | Inactive owner | — | 合计 | `inactive` |  |
| 受流程约束 | Managed by workflow | — | 合计 | `managed` |  |
| 关联单票 | Linked jobs | — | 去重计数 | `jobs` |  |
| 已完成 | Completed | — | 合计 | `finished` |  |
| 已取消或替代 | Cancelled or superseded | — | 合计 | `cancelled` |  |
| 按期完成率 | On time | % | 满足条件的样本占比 | `ontime` | 仅含已完成任务。 |
| 平均处理用时 | Time to completion | h | 平均值 | `elapsed` |  |
| 待办平均天数 | Open age | 天 / days | 平均值 | `age` |  |
| 平均逾期天数 | Days overdue | 天 / days | 平均值 | `late_days` | 仅统计逾期未处理项。 |

[返回目录](#目录)

## cases

**客户服务工单 · Customer service cases**

每张工单一次。状态按查询时点，逾期取工单、当前任务与团队目标中最早期限。在办时按当前责任人归集，待接手仍由分派人负责，已办结取实际交付人。

可查看的岗位包括管理员、主管、操作、销售、财务、定价、客服、关务、仓储、运输调度、会计、审计。

按**登记日**、工单跟进日、结论日选取日期。

可按状态、类别、申请方式、单票、**负责人**、经办团队、客户、运输方式、业务方向、货类、线路、起运地、目的地、起运国家或地区、目的国家或地区分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 服务工单数 | Cases | — | 按行计数 | `total` |  |
| 未结工单 | Open cases | — | 合计 | `active` |  |
| **逾期未结** | Overdue open | — | 合计 | `overdue` |  |
| 待指定经办人工单 | Awaiting assignment | — | 合计 | `unassigned` |  |
| 等客户处理 | Waiting for customer | — | 合计 | `customer_wait` |  |
| 待内部处理 | With forwarder | — | 合计 | `office_wait` |  |
| 等客户交件 | Awaiting original or correction | — | 合计 | `originals` |  |
| 待核收或确认单证 | File checks pending | — | 合计 | `check` |  |
| 门户未首复 | Open without portal reply | — | 合计 | `unreturned` |  |
| 平均首次回应用时 | Average first reply | h | 平均值 | `response` | 仅门户申请，计算至首次对客消息、补件要求、报价发布或结果交付，内部备注不计。 |
| 已办结 | Completed | — | 合计 | `completed` |  |
| 客户拒绝 | Declined | — | 合计 | `declined` |  |
| 已撤回 | Withdrawn | — | 合计 | `withdrawn` |  |
| 原期办结率 | Completed by original due date | % | 满足条件的样本占比 | `punctual` | 仅含首条工单任务期限可核的已办结工单。 |
| 办结缺原期限 | Completed without original due | — | 合计 | `unknown` |  |
| 平均办结用时 | Time to completion | h | 平均值 | `resolution` | 含等待客户时间，仅计已办结。 |
| 文件退补次数 | Files returned for correction | — | 合计 | `corrective` |  |
| 交付返工次数 | Rework requests | — | 合计 | `rework` |  |
| 历次任务 | Tasks across stages | — | 合计 | `duties` |  |
| 任务改派次数 | Team reassignments | — | 合计 | `handovers` | 仅计团队内原负责人更换，不含首次分派或业务阶段切换。 |
| 关联单票 | Linked jobs | — | 去重计数 | `jobs` |  |

[返回目录](#目录)

## quotes

**报价转化 · Quote conversion**

以报价记录为单位，含同一询价的备选报价和已撤销版本。成交须有客户接受记录及已生成的单票。内部退回与客户拒绝分开。

可查看的岗位包括管理员、主管、销售、财务、定价、会计、审计。

按**报价建单日**、审核日、出具日、客户结论日、成交日选取日期。

可按运输方式、业务方向、货类、**客户**、承运人、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、状态、审核人、客户答复、负责人分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 报价数 | Quotes | — | 按行计数 | `offers` |  |
| 关联询价 | Inquiries | — | 去重计数 | `enquiries` |  |
| 成交报价 | Converted | — | 合计 | `accepted` |  |
| **报价转化率** | Conversion rate | % | 满足条件的样本占比 | `conversion` | 成交报价占所选报价记录的比例。 |
| 已审核 | Reviewed | — | 合计 | `reviewed` |  |
| 已批待接受 | Approved, awaiting acceptance | — | 合计 | `awaiting` |  |
| 登记出具 | Recorded issues | — | 合计 | `issued` |  |
| 待出具 | Not yet issued | — | 合计 | `unissued` |  |
| 收悉待答复 | Receipt acknowledged | — | 合计 | `acknowledged` |  |
| 客户同意 | Confirmed incl. direct conversions | — | 合计 | `agreed` |  |
| 已同意待转单 | Agreed, awaiting conversion | — | 合计 | `handover` |  |
| 要求改价 | Revision requests | — | 合计 | `revision` |  |
| 不再改报 | Repricing discontinued | — | 合计 | `stopped` |  |
| 客户拒绝 | Customer declined | — | 合计 | `client_declined` |  |
| 因补件暂停 | Held for new evidence | — | 合计 | `source_hold` |  |
| 内部退回 | Internally rejected | — | 合计 | `declined` |  |
| 过期未成交 | Expired | — | 合计 | `expired` |  |
| 已撤销 | Withdrawn | — | 合计 | `void` |  |
| 成交后取消 | Jobs cancelled after acceptance | — | 合计 | `cancelled` |  |
| 平均审核用时 | Review time | h | 平均值 | `hours` |  |
| 平均成交用时 | Time to acceptance | h | 平均值 | `turnaround` |  |

[返回目录](#目录)

## profit

**业务毛利 · Job profitability**

按单票业务日期选取有报价或费用的未取消业务。当前有效收入减成本，含预估，扣除已登记税额，不含代收代付。报价差额只比较有对应报价的业务。

可查看的岗位包括管理员、主管、销售、财务、定价、会计、审计。

按**建单日**、最新计划离港日、最新计划抵港日、实际离港日、实际抵港日、签收日选取日期。

可按单票、运输方式、业务方向、货类、**客户**、承运人、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **预计业务毛利** | Projected gross profit | 报表币种 | 合计 | `profit` |  |
| 业务毛利率 | Gross margin | % | 合计后相除 · 分母 `revenue` | `margin_pct` | 合计业务毛利 ÷ 合计净收入，净收入为零时不计算。 |
| 预计净收入 | Projected net revenue | 报表币种 | 合计 | `revenue` |  |
| 预计净成本 | Projected net cost | 报表币种 | 合计 | `cost` |  |
| 已开账毛利 | Billed gross profit | 报表币种 | 合计 | `billed_profit` | 仅计算当前有效已开应收与应付的未税差额。 |
| 已开净收入 | Billed net sales | 报表币种 | 合计 | `billed_revenue` |  |
| 已开净成本 | Billed net cost | 报表币种 | 合计 | `billed_cost` |  |
| 待开净收入 | Unbilled revenue | 报表币种 | 合计 | `estimated_revenue` |  |
| 待开净成本 | Unbilled costs | 报表币种 | 合计 | `estimated_cost` |  |
| 待开账毛利 | Unbilled profit | 报表币种 | 合计 | `estimated_profit` | 待开净收入减待开净成本，单票尚未开齐时可为负。 |
| 其中已预提 | Of which accrued | 报表币种 | 合计 | `accrued` | 已包含在待开净成本内。 |
| 报价售价 | Quoted sales | 报表币种 | 有记录才合计 | `quoted_sell` |  |
| 报价买价 | Quoted buy | 报表币种 | 有记录才合计 | `quoted_buy` |  |
| 报价毛利 | Quoted gross profit | 报表币种 | 有记录才合计 | `quoted_profit` |  |
| 收入较报价 | Revenue vs quote | 报表币种 | 有记录才合计 | `revenue_delta` |  |
| 成本较报价 | Cost vs quote | 报表币种 | 有记录才合计 | `cost_delta` |  |
| 毛利较报价 | Profit vs quote | 报表币种 | 有记录才合计 | `profit_delta` |  |
| 开应付前预估 | AP before billing | 报表币种 | 有记录才合计 | `ap_baseline` | 限已开应付且留有原费用预估的行。 |
| 应付净额较预估 | Net AP vs estimate | 报表币种 | 有记录才合计 | `ap_delta` | 已开应付未税额减对应行开账前预估。 |
| 实际业务毛利 | Actual gross profit | 报表币种 | 有记录才合计 | `actual_profit` | 仅限应收应付已开齐且未税收入为正的单票。跨币种须使用指定汇率表。 |
| 实际毛利率 | Actual gross margin | % | 合计后相除 · 分母 `billed_revenue` | `actual_margin_pct` | 实际业务毛利合计 ÷ 对应票的已开未税收入合计。 |
| 可核实毛利票数 | Jobs with actual profit | — | 合计 | `actual_jobs` |  |
| 实际毛利待核票数 | Jobs awaiting actual profit | — | 合计 | `incomplete_jobs` |  |
| 业务票数 | Jobs | — | 按行计数 | `jobs` |  |
| 亏损票数 | Loss-making jobs | — | 合计 | `negative` |  |

[返回目录](#目录)

## costs

**费用核销与差异 · Charge reconciliation**

按费用日期选取非作废记录，展示当前状态。开账与核销按含税额，业务净额扣除已登记税额并排除代收代付。

可查看的岗位包括管理员、主管、销售、财务、定价、会计、审计。

按**费用登记日**、开账日、到期日选取日期。

可按**往来方**、收付方向、费用项目、费用原币、代收代付、服务工单、单票、运输方式、业务方向、货类、客户、承运人、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语、状态分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 费用数 | Charges | — | 按行计数 | `charges` |  |
| 预估应收 | Unbilled AR | 报表币种 | 合计 | `estimated_AR` |  |
| 已开应收 | Billed AR | 报表币种 | 合计 | `billed_AR` |  |
| 应收已核销 | Settled AR | 报表币种 | 合计 | `settled_AR` |  |
| **应收未核销** | Open AR | 报表币种 | 合计 | `unpaid_AR` |  |
| 应收逾期 | Overdue AR | 报表币种 | 合计 | `overdue_AR` |  |
| 预估应付 | Unbilled AP | 报表币种 | 合计 | `estimated_AP` |  |
| 其中已预提 | Of which accrued | 报表币种 | 合计 | `accrued` |  |
| 已开应付 | Billed AP | 报表币种 | 合计 | `billed_AP` |  |
| 应付已核销 | Settled AP | 报表币种 | 合计 | `settled_AP` |  |
| 应付未核销 | Open AP | 报表币种 | 合计 | `unpaid_AP` |  |
| 应付逾期 | Overdue AP | 报表币种 | 合计 | `overdue_AP` |  |
| 开账前预估 | Pre-bill estimate | 报表币种 | 有记录才合计 | `estimate` | 限留有原预估的已开费用行。 |
| 开账差额 | Bill variance | 报表币种 | 有记录才合计 | `variance` | 当前有效含税账单额减该行开账前预估。 |
| 应收税额 | AR tax | 报表币种 | 合计 | `ar_tax` |  |
| 应付税额 | AP tax | 报表币种 | 合计 | `ap_tax` |  |
| 业务净收入 | Net sales | 报表币种 | 合计 | `net_sale` |  |
| 业务净成本 | Net costs | 报表币种 | 合计 | `net_cost` |  |
| 代收代付 | Pass-throughs | 报表币种 | 合计 | `pass_amount` |  |

[返回目录](#目录)

## billflow

**签收与应收开立 · Delivery to billing**

每笔有效单票应收计一次。按选定日期找费用，签收后待开金额按当前预估，已开金额按当前有效含税数。排除期初、代收和作废，不代表期末余额。

可查看的岗位包括管理员、主管、销售、财务、定价、会计、审计。

按**签收日**、实际抵港日、实际离港日、预估录入日、批次制单日、开账日选取日期。

可按**制单进度**、签收待开时长、往来方、费用项目、费用原币、单票、制单批次、制单人、审核人、运输方式、业务方向、货类、客户、承运人、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **签收待开金额** | Delivered unbilled AR | 报表币种 | 合计 | `unbilled` | 仅签收后尚未登记应收的有效预估。 |
| 签收待开票数 | Delivered jobs awaiting billing | — | 去重计数 | `unbilled_jobs` | 按单票去重，同一票可能涉及不同办理进度。 |
| 待开等待天数 | Days awaiting billing | 天 / days | 平均值 | `wait_days` | 仅按已签收待开费用，取签收日至今天的自然日。 |
| 签收应收开立率 | Billing rate after delivery | % | 满足条件的样本占比 | `billed_pct` | 已开费用笔数除以已签收的有效应收费用笔数。 |
| 当前应收含预估 | Current gross AR including estimates | 报表币种 | 合计 | `gross` | 每笔取有效开账金额或尚未开账的预估，含税且不扣除收款。 |
| 应收费用笔数 | Receivable charge count | — | 按行计数 | `lines` |  |
| 涉及单票数 | Related shipments | — | 去重计数 | `jobs` |  |
| 关联账单数 | Linked bills | — | 去重计数 | `bills` | 仅统计已有内部账单的费用。 |
| 签收待开笔数 | Delivered unbilled lines | — | 合计 | `pending` |  |
| 回单签妥待开金额 | Unbilled AR after delivery by receipt | 报表币种 | 合计 | `proof_pending` | 签收待开金额中，通过承运来件实收凭单完成末端签收的应收预估。每笔费用只计一次，不另行相加。 |
| 签收未制单金额 | Delivered AR without drafts | 报表币种 | 合计 | `unassigned` |  |
| 签收草稿金额 | Delivered AR in draft | 报表币种 | 合计 | `draft` |  |
| 签收待复核金额 | Delivered AR in review | 报表币种 | 合计 | `review` |  |
| 签收退回金额 | Delivered AR returned | 报表币种 | 合计 | `returned` |  |
| 签收超过七天待开金额 | AR unbilled over seven days after delivery | 报表币种 | 合计 | `over_week` |  |
| 未开账拟开金额 | Proposed unposted gross | 报表币种 | 有记录才合计 | `proposed` | 草稿、退回与送审中的账单行拟开金额，不与原预估相加。 |
| 签收应收合计 | Gross AR on delivered jobs | 报表币种 | 合计 | `delivered_AR` |  |
| 签收已开金额 | Billed AR on delivered jobs | 报表币种 | 合计 | `billed_AR` |  |
| 待复核账单数 | Bills awaiting review | — | 去重计数 | `submitted_bills` |  |
| 待复核天数 | Days in review | 天 / days | 平均值 | `review_days` | 按待复核费用行计算，自本版送审日至今。 |
| 签收前开账笔数 | Charges billed before delivery | — | 合计 | `before` |  |
| 签收至开账天数 | Delivery to issue days | 天 / days | 平均值 | `to_issue` | 按有效开账日计算，签收前开账计零天，排除推定日期。 |
| 签收至登记天数 | Delivery to posting days | 天 / days | 平均值 | `to_record` | 签收日至系统实际登记日，提前登记计零天。 |
| 开账至登记天数 | Issue to posting days | 天 / days | 平均值 | `entry_delay` | 有明确开账及实际登记日期的应收行。 |
| 开账或登记日待核实笔数 | Unverified billing dates | — | 合计 | `missing_day` |  |

[返回目录](#目录)

## feecheck

**签收后计费核对 · Billing after delivery**

每票签收业务计一次，不分币种，含签收后结案。只查每侧有无有效费用或已复核的说明。计入预估和关联本票的期初往来，排除作废、代收代付。反映当前状态，金额与核销须另核。

可查看的岗位包括管理员、主管、财务、会计、审计。

按**签收日**、建单日、实际离港日、实际抵港日选取日期。

可按**计费缺项**、应收依据、应付依据、运输方式、业务方向、货类、客户、承运人、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **计费待核票数** | Jobs with billing gaps | — | 合计 | `gaps` | 任一侧无有效费用且缺已核准依据。两侧均缺只算一票。 |
| 签收缺应收票数 | Delivered jobs missing AR | — | 合计 | `missing_ar` |  |
| 签收缺应付票数 | Delivered jobs missing AP | — | 合计 | `missing_ap` |  |
| 双侧留痕率 | Share with both sides documented | % | 满足条件的样本占比 | `ready_pct` | 两侧均有费用或已核准依据的单票占比。未检查金额或核销。 |
| 签收核对票数 | Delivered jobs checked | — | 按行计数 | `jobs` |  |
| 应收应付均缺票数 | Jobs missing both AR and AP | — | 合计 | `both_missing` |  |
| 有成本缺应收票数 | Jobs with AP charges but no AR basis | — | 合计 | `expenses_only` |  |
| 含预估待开票数 | Jobs with estimates still to bill | — | 合计 | `estimates` |  |
| 计费例外已核准票数 | Jobs with approved billing exceptions | — | 合计 | `explained` |  |
| 并票计费票数 | Jobs billed on another shipment | — | 合计 | `combined` |  |
| 计费依据待复核票数 | Jobs awaiting billing basis review | — | 合计 | `review` | 含已补录费用但申请尚未退回或撤回的单票。 |
| 计费依据失效票数 | Jobs with an out-of-date billing basis | — | 合计 | `stale` |  |
| 缺费限制结案票数 | Open jobs blocked by missing charges | — | 合计 | `blocked` | 按现行机构制度，仅查缺项限制。 |
| 已结案待核计费票数 | Closed jobs with billing gaps | — | 合计 | `closed_gap` |  |
| 缺费平均等待天数 | Days since delivery for billing gaps | 天 / days | 平均值 | `wait_days` | 按当前待核票和有效签收日计算自然日。 |
| 签收超七天待核计费票数 | Billing gaps over seven days after delivery | — | 合计 | `over_week` |  |

[返回目录](#目录)

## postings

**账款发生与收付 · Billing and settlement activity**

按凭证生效日统计，含税与代收代付。核销含预款抵扣并减冲回。异币收付按账单币种核销、银行币种计资金。资金含预收预付、退回和收付冲回，不重复计算抵扣。期初迁入及转回仅改变未结余额。单票属性取当前记录。

可查看的岗位包括管理员、主管、财务、会计、审计。

按**凭证生效日**选取日期。

可按凭证类型、**往来方**、收付方向、费用项目、费用原币、代收代付、单票、运输方式、业务方向、货类、客户、承运人、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 资金流入 | Cash in | 报表币种 | 合计 | `inflow` |  |
| 资金流出 | Cash out | 报表币种 | 合计 | `outflow` |  |
| **净资金流入** | Net cash flow | 报表币种 | 合计 | `cash` |  |
| 客户净收款 | Net customer receipts | 报表币种 | 合计 | `cash_AR` |  |
| 供应商净付款 | Net supplier payments | 报表币种 | 合计 | `cash_AP` |  |
| 预收减退回 | Customer advances less refunds | 报表币种 | 合计 | `advance_AR` |  |
| 预付减退回 | Supplier advances less refunds | 报表币种 | 合计 | `advance_AP` |  |
| 应收开立原额 | AR · Gross issued | 报表币种 | 合计 | `billed_AR` |  |
| 应收冲减及作废 | AR · Credits and voids | 报表币种 | 合计 | `reduced_AR` |  |
| 应收开账净变动 | AR · Issued less credits and voids | 报表币种 | 合计 | `net_billed_AR` |  |
| 应收单列税额变动 | AR · Tax movement | 报表币种 | 合计 | `tax_AR` |  |
| 应收核销原额 | AR · Gross applied | 报表币种 | 合计 | `applied_AR` |  |
| 应收核销冲回 | AR · Reversals | 报表币种 | 合计 | `reversed_AR` |  |
| 应收净核销 | AR · Net applied | 报表币种 | 合计 | `settled_AR` |  |
| 应收其中预款净抵扣 | AR · Of which advance offsets | 报表币种 | 合计 | `offset_AR` |  |
| 应收期初迁入净额 | AR · Net carried in | 报表币种 | 合计 | `carried_AR` |  |
| 应收未结变动 | AR · Change in open amount | 报表币种 | 合计 | `change_AR` |  |
| 应付开立原额 | AP · Gross issued | 报表币种 | 合计 | `billed_AP` |  |
| 应付冲减及作废 | AP · Credits and voids | 报表币种 | 合计 | `reduced_AP` |  |
| 应付开账净变动 | AP · Issued less credits and voids | 报表币种 | 合计 | `net_billed_AP` |  |
| 应付单列税额变动 | AP · Tax movement | 报表币种 | 合计 | `tax_AP` |  |
| 应付核销原额 | AP · Gross applied | 报表币种 | 合计 | `applied_AP` |  |
| 应付核销冲回 | AP · Reversals | 报表币种 | 合计 | `reversed_AP` |  |
| 应付净核销 | AP · Net applied | 报表币种 | 合计 | `settled_AP` |  |
| 应付其中预款净抵扣 | AP · Of which advance offsets | 报表币种 | 合计 | `offset_AP` |  |
| 应付期初迁入净额 | AP · Net carried in | 报表币种 | 合计 | `carried_AP` |  |
| 应付未结变动 | AP · Change in open amount | 报表币种 | 合计 | `change_AP` |  |
| 发生凭证数 | Vouchers | — | 按行计数 | `events` |  |
| 涉及现金的收付单 | Cash remittances | — | 去重计数 | `transfers` | 按单号去重，冲回与原收付沿用同一单号，单项核销可能没有收付单。 |
| 推定日期数 | Inferred dates | — | 合计 | `inferred` |  |

[返回目录](#目录)

## aging

**应收账龄 · AR aging**

账龄按到期日分档，含代收代付。汇总与分组取截止日余额，趋势按各段期末余额。推定开账日需回查原始凭据。

可查看的岗位包括管理员、主管、销售、财务、定价、会计、审计。

按**期末业务日**选取日期。

可按账龄分档、**往来方**、收付方向、费用项目、费用原币、代收代付、服务工单、单票、运输方式、业务方向、货类、客户、承运人、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **期末未核销** | Closing balance | 报表币种 | 合计 | `balance` |  |
| 逾期合计 | Overdue | 报表币种 | 合计 | `overdue` |  |
| 未逾期 | Not overdue | 报表币种 | 合计 | `current` |  |
| 逾期 1–30 天 | 1–30 days | 报表币种 | 合计 | `late30` |  |
| 逾期 31–60 天 | 31–60 days | 报表币种 | 合计 | `late60` |  |
| 逾期 61–90 天 | 61–90 days | 报表币种 | 合计 | `late90` |  |
| 逾期超过 90 天 | Over 90 days | 报表币种 | 合计 | `older` |  |
| 推定开账日行数 | Lines with inferred dates | — | 合计 | `inferred` |  |
| 未结行数 | Open lines | — | 按行计数 | `charges` |  |

[返回目录](#目录)

## payable_age

**应付账龄 · AP aging**

账龄按到期日分档，含代收代付。汇总与分组取截止日余额，趋势按各段期末余额。推定开账日需回查原始凭据。

可查看的岗位包括管理员、主管、销售、财务、定价、会计、审计。

按**期末业务日**选取日期。

可按账龄分档、**往来方**、收付方向、费用项目、费用原币、代收代付、服务工单、单票、运输方式、业务方向、货类、客户、承运人、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **期末未核销** | Closing balance | 报表币种 | 合计 | `balance` |  |
| 逾期合计 | Overdue | 报表币种 | 合计 | `overdue` |  |
| 未逾期 | Not overdue | 报表币种 | 合计 | `current` |  |
| 逾期 1–30 天 | 1–30 days | 报表币种 | 合计 | `late30` |  |
| 逾期 31–60 天 | 31–60 days | 报表币种 | 合计 | `late60` |  |
| 逾期 61–90 天 | 61–90 days | 报表币种 | 合计 | `late90` |  |
| 逾期超过 90 天 | Over 90 days | 报表币种 | 合计 | `older` |  |
| 推定开账日行数 | Lines with inferred dates | — | 合计 | `inferred` |  |
| 未结行数 | Open lines | — | 按行计数 | `charges` |  |

[返回目录](#目录)

## air

**空运订舱 · Air bookings**

按主单承运人及全程起讫地统计，每批只计一次。实际响应采用凭据时刻，系统登记用时另列。

可查看的岗位包括管理员、主管、操作、销售、财务、只读、定价、客服、关务、仓储、运输调度、会计、审计。

按**订舱登记日**、实际申请日、实际首次答复日选取日期。

可按**承运人**、线路、起运地、目的地、起运国家或地区、目的国家或地区、订舱方、负责人、业务方向、状态、公司或分支分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 订舱批次 | Bookings | — | 按行计数 | `orders` |  |
| 主单作业 | Master files | — | 去重计数 | `files` |  |
| 关联单票 | Jobs | — | 去重计数 | `jobs` |  |
| 曾获确认 | Ever confirmed | — | 合计 | `accepted` |  |
| 补录确认 | Prior confirmations | — | 合计 | `received` |  |
| 拒舱 | Declined | — | 合计 | `rejected` |  |
| 待确认 | Pending | — | 合计 | `waiting` |  |
| 取消 | Cancelled | — | 合计 | `cancelled` |  |
| 待复核 | Review needed | — | 合计 | `review` |  |
| **承运确认率** | Acceptance | % | 满足条件的样本占比 | `confirmed` | 已确认在已确认和已拒绝批次中的比例。包含确认后取消。 |
| 平均实际响应时长 | Actual response time | h | 平均值 | `actual_response` | 按凭据上的申请至首次确认或拒舱时刻计算，补录时也须有两个时刻。 |
| 响应时刻齐备率 | Response time coverage | % | 满足条件的样本占比 | `time_coverage` | 曾确认和已拒绝的批次中，实际申请和首次答复时刻齐备的占比。 |
| 响应时刻不全 | Missing response times | — | 合计 | `untimed` | 仅计曾确认或拒舱且缺少至少一个实际时刻的批次。 |
| 平均回复登记用时 | Reply logging interval | h | 平均值 | `response` | 从申请登记到首次确认或拒绝登记。 |
| 曾触发复核 | Flagged for review | — | 合计 | `flagged` | 因班期或衔接变动触发过复核的订舱批次，复核完成仍计入。 |
| 曾改配批次 | Rebooked lots | — | 合计 | `rebooked` | 记录过航段替换的订舱批次，多次替换只计一次。 |
| 原订到达准点率 | On time vs first confirmation | % | 满足条件的样本占比 | `original_ontime` | 对比首次确认时的末程预计到达与有效末程实际到达，改配仍沿用首次确认。缺少任一时刻的批次不计。 |
| 原订平均到达延误 | Delay vs first confirmation | 分钟 / min | 平均值 | `original_delay` | 按有原订末程到达计划和实际到达的批次计算，提前或准时为零。 |
| 登记件数 | Recorded pieces | — | 合计 | `pieces` |  |
| 登记毛重 | Recorded weight | kg | 合计 | `kg` |  |
| 登记体积 | Recorded volume | m³ | 合计 | `cbm` |  |

[返回目录](#目录)

## flights

**航司与航班 · Airline activity**

按承运航段与配载批次统计。航班、单票与主单分别去重。起飞件重按航段累加，中转会重复承运，首程指标只计首次起飞。准点按当前航班计划与实际登记时刻比较。

可查看的岗位包括管理员、主管、操作、销售、财务、只读、定价、客服、关务、仓储、运输调度、会计、审计。

按**实际起飞日**、实际抵达日、计划起飞日、计划抵达日选取日期。

可按**承运人**、线路、起运地、目的地、起运国家或地区、目的国家或地区、订舱方、航班号、机型、航段类型、状态、业务方向、公司或分支分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 批次航段 | Lot segments | — | 按行计数 | `legs` |  |
| 航班数 | Flights | — | 去重计数 | `flights` |  |
| 已起飞航班 | Flights departed | — | 去重计数 | `airborne` |  |
| 实际承运票数 | Jobs flown | — | 去重计数 | `carried` | 在所选范围内按已起飞航段的单票去重。一票拆批或中转仍只计一票。 |
| 主单作业 | Master files | — | 去重计数 | `files` |  |
| 关联单票 | Jobs | — | 去重计数 | `jobs` |  |
| 订舱批次 | Bookings | — | 去重计数 | `bookings` |  |
| 已起飞批次航段 | Departed lot segments | — | 合计 | `departed` |  |
| 航段件数 | Flown pieces | — | 合计 | `pieces` |  |
| **航段承运毛重** | Flown weight | kg | 合计 | `kg` |  |
| 航段体积 | Flown volume | m³ | 合计 | `cbm` |  |
| 首程毛重 | First-leg weight | kg | 合计 | `first_kg` |  |
| 首程件数 | First-leg pieces | — | 合计 | `first_pieces` |  |
| 航段配载毛重 | Planned weight | kg | 合计 | `planned_kg` |  |
| 待复核航段 | For review | — | 合计 | `change` |  |
| 航班取消待处理 | On cancelled flights | — | 合计 | `cancelled_flight` |  |
| 批次起飞准点率 | On-time departures | % | 满足条件的样本占比 | `dep_ontime` |  |
| 批次到达准点率 | On-time arrivals | % | 满足条件的样本占比 | `arr_ontime` |  |
| 批次平均起飞延误 | Departure delay | 分钟 / min | 平均值 | `dep_delay` |  |
| 批次平均到达延误 | Arrival delay | 分钟 / min | 平均值 | `arr_delay` |  |

[返回目录](#目录)

## ocean

**海运订舱 · Sea bookings**

每版提交一条，撤销和变更单列。首次接受率仅比较已回复的初次订舱。办理方式依据操作员登记的凭据，外部自动交换独立于本系统。

可查看的岗位包括管理员、主管、操作、销售、财务、只读、定价、客服、关务、仓储、运输调度、会计、审计。

按**申请日**、回执日选取日期。

可按**承运人**、线路、起运地、目的地、起运国家或地区、目的国家或地区、运输方式、业务方向、服务类型、装载单元、办理关系、货类、公司或分支、状态、类别、承运回复、负责人、申请方式、回执方式分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 申请及补认版本 | Request revisions | — | 按行计数 | `requests` |  |
| 订舱数 | Bookings | — | 去重计数 | `booking` |  |
| 初次申请 | Initial requests | — | 合计 | `initial` |  |
| 首次确认 | First-pass accepts | — | 合计 | `accepted` |  |
| **首次接受率** | Initial acceptance | % | 满足条件的样本占比 | `acceptance` | 已答复的初次申请中直接接受的比例。 |
| 曾获确认比例 | Ever confirmed | % | 满足条件的样本占比 | `converted` | 所有初次申请中已取得确认号的比例，含补正后确认和确认后取消。 |
| 首次拒绝 | Initial declines | — | 合计 | `rejected` |  |
| 需补正 | Changes requested | — | 合计 | `changed` |  |
| 变更提交 | Amendments filed | — | 合计 | `amend` |  |
| 确认取消 | Accepted cancellations | — | 合计 | `cancelled` |  |
| 待回执 | Pending | — | 合计 | `awaiting` |  |
| 书面补认 | Reconciliations | — | 合计 | `supplement` |  |
| 实际答复 | Replies | — | 合计 | `responded` |  |
| 平均首次响应 | Mean first response | h | 平均值 | `first_response` | 已答复的初次申请，含首次要求补正或拒绝。 |
| 平均响应 | Mean response | h | 平均值 | `response` | 所有已答复版本，排除同步补认。 |
| 人工提交 | Manually filed | — | 合计 | `manual` |  |
| 外部自动提交 | External automation | — | 合计 | `external` |  |
| 提交方式未知 | Unknown channel | — | 合计 | `unknown` |  |
| 自动提交比例 | Automated submissions | % | 满足条件的样本占比 | `automation` | 有明确方式的提交中外部自动交换占比。 |
| 人工提交比例 | Manual submission share | % | 满足条件的样本占比 | `manual_share` | 已知提交方式中非自动办理的比例，含人工录入外部门户。 |
| 回复方式未知 | Unknown reply channel | — | 合计 | `reply_unknown` |  |
| 自动回复比例 | Automated replies | % | 满足条件的样本占比 | `auto_reply` | 有明确方式的实际回复中外部自动交换占比。 |
| 人工回复比例 | Manual reply share | % | 满足条件的样本占比 | `manual_reply` | 实际回复中方式已知且非自动的占比，排除书面补认。 |

[返回目录](#目录)

## forward

**待履行订舱 · Forward book**

按最新预计离港日查看已提交但尚未启运的海运订舱。对照本地过去 90 天同承运人、同起讫地已回复的初次申请，排除本单。

可查看的岗位包括管理员、主管、操作、销售、财务、只读、定价、客服、关务、仓储、运输调度、会计、审计。

按**最新预计离港**选取日期。

可按**承运人**、线路、起运地、目的地、起运国家或地区、目的国家或地区、运输方式、业务方向、服务类型、装载单元、办理关系、货类、公司或分支、状态、订舱方、历史样本、跟进建议分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **待履行** | Unfulfilled | — | 按行计数 | `bookings` |  |
| 确认待启运 | Confirmed | — | 合计 | `confirmed` |  |
| 待确认或撤销 | Not firm | — | 合计 | `open` |  |
| 当前已确认占比 | Confirmed share | % | 满足条件的样本占比 | `confirmed_share` |  |
| 待回复 | Awaiting reply | — | 合计 | `pending` |  |
| 需补正 | Amend | — | 合计 | `change` |  |
| 撤销待复 | Cancellation pending | — | 合计 | `cancelling` |  |
| 已过截点待确认 | Cut-off missed | — | 合计 | `cutoff` |  |
| 已过计划日 | Past ETD | — | 合计 | `late` |  |
| 计划箱位 | Container slots | — | 合计 | `containers` |  |
| 优先跟进 | Priority follow-up | — | 合计 | `watch` | 计划已过、需补正或变更待核、未确认且已过或接近截点、久候首复，按订舱去重。 |
| 临近截点待确认 | Cut-off approaching | — | 合计 | `near` | 未确认且截点在今天或明天，无截点按预计离港日。 |
| 变更待核 | Recheck changes | — | 合计 | `revision` |  |
| 久候首次回执 | Slow first replies | — | 有记录才合计 | `slow` | 仅待首次回执且有至少 10 份历史样本的申请，截至今日零时的等待时长严格超过历史 P90。 |
| 平均已等时长 | Mean wait at midnight | h | 平均值 | `waiting` | 所有待回复版本含撤舱及变更，按本地今日零时计算，今日申请为零。 |
| 逐单历史首复中位均值 | Mean reference median | h | 平均值 | `median` | 先逐票取同线路同承运人首次回执时长的中位数，再对有样本的预约取平均。 |
| 逐单历史首复 P90 均值 | Mean reference P90 | h | 平均值 | `lead` | 逐票从至少十份样本中取覆盖九成的时长，再按有足够样本的订舱取平均。 |
| 有历史对照 | With benchmarks | — | 合计 | `with_history` |  |
| 历史接受率参考 | Reference acceptance | % | 平均值 | `history` | 以待履行订舱为权重的逐票历史接受率均值。无样本的订舱不参与。 |

[返回目录](#目录)

## sailings

**海运和内河船期表现 · Sea and river schedule reliability**

每份已确认且未撤销的订舱计一次。实船回执按机构当地日与原订及当前计划分别比较。未登记回执的订舱不计入准点率。

可查看的岗位包括管理员、主管、操作、销售、财务、只读、定价、客服、关务、仓储、运输调度、会计、审计。

按**当前计划抵港日**、当前计划离港日、原订抵港日、原订离港日、实船抵港日、实船离港日选取日期。

可按**承运人**、线路、起运地、目的地、起运国家或地区、目的国家或地区、运输方式、业务方向、服务类型、装载单元、办理关系、货类、公司或分支、状态、船名、航次、订舱方分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 有确认的订舱数 | Committed bookings | — | 按行计数 | `bookings` |  |
| 船期与原订不同 | Changed since first confirmation | — | 合计 | `changed` |  |
| 船名或航次与原订不同 | Different vessel or voyage | — | 合计 | `switched` |  |
| 计划与最近确认不符 | Plan differs from last confirmation | — | 合计 | `pending` |  |
| 有实船离港回执 | Departure recorded | — | 合计 | `dep_recorded` |  |
| 有实船抵港回执 | Arrival recorded | — | 合计 | `arr_recorded` |  |
| 逾期缺离港回执 | Overdue departure evidence | — | 合计 | `dep_missing` |  |
| 逾期缺抵港回执 | Overdue arrival evidence | — | 合计 | `arr_missing` |  |
| 按原订离港准点率 | Departure punctuality vs original ETD | % | 满足条件的样本占比 | `dep_original` | 第一份承运确认或代理预报中的离港日。 |
| **按原订抵港准点率** | Arrival punctuality vs original ETA | % | 满足条件的样本占比 | `arr_original` | 第一份承运确认或代理预报中的抵港日。 |
| 按当前计划离港准点率 | Departure punctuality vs current ETD | % | 满足条件的样本占比 | `dep_current` |  |
| 按当前计划抵港准点率 | Arrival punctuality vs current ETA | % | 满足条件的样本占比 | `arr_current` |  |
| 较原订平均离港延误 | Mean departure delay vs original ETD | 天 / days | 平均值 | `dep_original_delay` |  |
| 较原订平均抵港延误 | Mean arrival delay vs original ETA | 天 / days | 平均值 | `arr_original_delay` |  |
| 较当前计划平均离港延误 | Mean departure delay vs current ETD | 天 / days | 平均值 | `dep_current_delay` |  |
| 较当前计划平均抵港延误 | Mean arrival delay vs current ETA | 天 / days | 平均值 | `arr_current_delay` |  |

[返回目录](#目录)

## porttime

**到港作业 · Port handling**

已装船的每箱或散货批次计一次。按所选日期归属，待办数反映当前状态，时长只统计起止时刻都齐全的单元。

可查看的岗位包括管理员、主管、操作、销售、财务、只读、定价、客服、关务、仓储、运输调度、会计、审计。

按**预计到港**、实船到港、卸船、提离、点收、还箱选取日期。

可按承运人、线路、起运地、**目的地**、起运国家或地区、目的国家或地区、运输方式、业务方向、服务类型、装载单元、办理关系、货类、公司或分支、状态、集运分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **作业单元** | Units | — | 按行计数 | `units` |  |
| 已到港待卸 | Awaiting discharge | — | 合计 | `unloading` |  |
| 已卸待提 | Awaiting collection | — | 合计 | `collecting` |  |
| 已提待还 | Awaiting empty return | — | 合计 | `returning` |  |
| 到港至卸船 | Arrival to discharge | 小时 / h | 平均值 | `before_discharge` |  |
| 卸船至提离 | Discharge to gate out | 小时 / h | 平均值 | `terminal` |  |
| 提离至还箱 | Gate out to empty return | 小时 / h | 平均值 | `empty` | 只计应还箱的集装箱。 |
| 到港至提离 | Arrival to gate out | 小时 / h | 平均值 | `arrival_out` |  |
| 无实船到港时间 | No vessel arrival time | — | 合计 | `missing` | 未到或未录入时刻。单票日期不作为时刻使用。 |
| 订舱数 | Bookings | — | 去重计数 | `booking` |  |

[返回目录](#目录)

## carriage

**承运履约 · Carrier performance**

每次委托计一项，单票去重。只用已收齐委托的原定交期计算准时率。分段按本段路线，其余按全程，运输方式和承运人取自委托。

可查看的岗位包括管理员、主管、操作、销售、财务、只读、定价、客服、关务、仓储、运输调度、会计、审计。

按**登记委托**、约定取货截止、约定交期、实际提货、签收完成选取日期。

可按类别、状态、服务类型、单票、运输方式、业务方向、货类、客户、**承运人**、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **委托数** | Orders | — | 按行计数 | `orders` |  |
| 涉及单票 | Distinct jobs | — | 去重计数 | `jobs` |  |
| 交付准时率 | On-time delivery | % | 满足条件的样本占比 | `ontime` |  |
| 逾期未完成 | Overdue now | — | 合计 | `overdue` |  |
| 按预约提货 | Within pickup window | % | 满足条件的样本占比 | `appointment` |  |
| 已收齐 | Complete | — | 合计 | `received` |  |
| 待交接 | Open | — | 合计 | `open` |  |
| 部分签收 | Partial receipts | — | 合计 | `partial` |  |
| 签收凭单数 | Receipt count | — | 合计 | `receipts` | 按本委托实际签收记录逐张计数，含分批和已收齐。 |
| 来自回单的签收凭单数 | Receipts from notices | — | 合计 | `from_notice` |  |
| 交接实收件数 | Pieces handed over | — | 合计 | `signed_pieces` | 按委托累计实收。跨多个运输段时同一件货可多次交接。 |
| 拒单 | Declined | — | 合计 | `declined` |  |
| 撤销 | Cancelled | — | 合计 | `cancelled` |  |
| 异常暂停 | On hold | — | 合计 | `holds` |  |
| 累计异常 | Events | — | 合计 | `issues` |  |
| 发生异常比例 | Orders with issues | % | 满足条件的样本占比 | `affected` | 不含拒单与撤销。 |
| 平均交接时长 | Pickup to final receipt | 小时 / h | 平均值 | `elapsed` |  |
| 平均延误时长 | Mean late delay | 小时 / h | 平均值 | `late_hours` | 只计算已完成但迟到的委托。 |

[返回目录](#目录)

## carriercost

**承运成本 · Carrier costs**

按当前关联的应付逐项核对。差额只计算已开账的当前金额减核定价。未开账及整笔冲销不参加实际额和差额计算。

可查看的岗位包括管理员、主管、销售、财务、定价、会计、审计。

按**费用关联**、核定、登记委托、约定取货截止、约定交期、实际提货、签收完成选取日期。

可按费用原币、往来方、费用项目、类别、状态、服务类型、单票、运输方式、业务方向、货类、客户、**承运人**、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **核定金额** | Approved | 报表币种 | 合计 | `approved` |  |
| 实际账单 | Billed | 报表币种 | 有记录才合计 | `actual` |  |
| 实际减核定 | Billed variance | 报表币种 | 有记录才合计 | `delta` |  |
| 尚未支付 | Outstanding | 报表币种 | 有记录才合计 | `outstanding` |  |
| 关联时金额 | At link | 报表币种 | 合计 | `linked` |  |
| 待收单预估 | Unbilled | 报表币种 | 有记录才合计 | `waiting` |  |
| 已付 | Paid | 报表币种 | 有记录才合计 | `paid` |  |
| 关联笔数 | Orders | — | 按行计数 | `orders` |  |
| 涉及单票 | Distinct jobs | — | 去重计数 | `jobs` |  |
| 已开账 | Billed lines | — | 合计 | `billed` |  |
| 新增预估 | New estimates | — | 合计 | `added` |  |
| 整笔冲销 | Reversed | — | 合计 | `void` |  |

[返回目录](#目录)

## contractcost

**合同采购核对 · Contract purchases**

每笔占用按供应商分组。计划与实际不含退还记录。仅全部开账、无暂停和冲销的组计入差额。按原币或选定汇率比较含税金额。

可查看的岗位包括管理员、主管、销售、财务、定价、会计、审计。

按**分配确认日**、原计划出发、实际出发选取日期。

可按费用原币、往来方、承运合同、单票、状态、比选策略、运输方式、业务方向、货类、客户、**承运人**、线路、起运地、目的地、起运国家或地区、目的国家或地区、装载单元、业务状态、负责人、集运、贸易术语分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **有效采购估算** | Active planned buy | 报表币种 | 有记录才合计 | `planned` |  |
| 未关联采购估算 | Unmatched plan | 报表币种 | 有记录才合计 | `unmatched` |  |
| 已开账金额 | Billed | 报表币种 | 有记录才合计 | `actual` |  |
| 实际减可比估算 | Purchase variance | 报表币种 | 有记录才合计 | `variance` | 仅对齐账的同一组供应商费用逐组比较。 |
| 可比采购估算 | Comparable plan | 报表币种 | 有记录才合计 | `comparable` |  |
| 关联时金额 | At link | 报表币种 | 有记录才合计 | `linked` |  |
| 未开账预估 | Unbilled linked charges | 报表币种 | 有记录才合计 | `waiting` |  |
| 尚未支付 | Outstanding | 报表币种 | 有记录才合计 | `outstanding` |  |
| 退还采购估算 | Released plan | 报表币种 | 有记录才合计 | `released` |  |
| 退还后仍开账 | Billed after release | 报表币种 | 有记录才合计 | `released_billed` |  |
| 分配批次 | Plans | — | 去重计数 | `plans` |  |
| 预留记录 | Draws | — | 去重计数 | `draws` |  |
| 业务票数 | Shipments | — | 去重计数 | `jobs` |  |
| 采购组数 | Purchases | — | 按行计数 | `purchases` |  |
| 预留中组数 | Groups held | — | 合计 | `held` |  |
| 已启运组数 | Groups departed | — | 合计 | `used` |  |
| 货量变化组数 | Quantity changed | — | 合计 | `changed` |  |
| 待关联组数 | Unlinked groups | — | 合计 | `unlinked` |  |
| 可比组数 | Comparable groups | — | 合计 | `complete` |  |
| 部分开账组数 | Part billed | — | 合计 | `partial` |  |
| 含冲销或作废组数 | Groups with reversals | — | 合计 | `reversed` |  |

[返回目录](#目录)

## advice

**建议成效 · Decision outcomes**

逐版统计智能方案。采纳、经办反馈、主管最近一次复盘和当前履约分别核算。转化、到达与结算仅跟踪本版生成的报价，不推断因果。

可查看的岗位包括管理员、主管、审计。

按**提出日**、处理日、经办评价日选取日期。

可按选择结果、**类别**、比选策略、经办反馈、最新复盘、主要因素、负责人、审核人、客户、运输方式、业务方向、货类、线路、承运人、建议引擎分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| 方案数 | Plans | — | 按行计数 | `plans` |  |
| 签收制单方案数 | Delivered AR proposals | — | 合计 | `preparations` |  |
| 建议制单原始行数 | Original lines drafted from advice | — | 合计 | `prepared_lines` | 按确认后生成的第一版草稿行计。 |
| 建议制单已入账行数 | Advice lines posted | — | 合计 | `original_postings` | 仅统计仍由原账单持有并已实际入账的原始行。 |
| 建议制单入账率 | Advice line posting rate | % | 合计后相除 · 分母 `prepared_lines` | `posted_share` | 原账单中仍有效且已入账的原始行除以初次草稿行数。排除暂留、新增和另开行。 |
| 账单研判 | Bill proposals | — | 合计 | `finance_reviews` |  |
| 应收跟进 | AR actions | — | 合计 | `collections` |  |
| 登记付款承诺 | Promises recorded | — | 合计 | `promises` |  |
| 付款申请 | Payment requests | — | 合计 | `payouts` |  |
| 已批未撤申请 | Approved requests retained | — | 合计 | `cleared` |  |
| 已付款且未冲回 | Payments posted, no reversals | — | 合计 | `disbursed` |  |
| 含冲回付款 | Reversed in part or full | — | 合计 | `returned` |  |
| 有推荐 | Recommendations | — | 合计 | `proposed` |  |
| 已执行（不含撤回） | Applied, not withdrawn | — | 合计 | `applied` |  |
| **原建议采纳率** | Adoption rate | % | 满足条件的样本占比 | `adoption` | 有明确推荐且已处理的版本中按推荐执行并保留的比例。分母含改选、未采纳及撤回，不含待确认、被修订版本。 |
| 按推荐执行 | Recommendation used | — | 合计 | `picked` |  |
| 人工改选 | Overrides | — | 合计 | `overridden` |  |
| 未采纳 | Declines | — | 合计 | `declined` |  |
| 待确认 | Pending | — | 合计 | `waiting` |  |
| 已修订 | Revisions | — | 合计 | `revised` |  |
| 已撤回 | Withdrawals | — | 合计 | `withdrawn` |  |
| 经办认可率 | Useful feedback | % | 满足条件的样本占比 | `useful` | 仅含已执行且有经办反馈的方案。 |
| 主管已复盘 | Assessed | — | 合计 | `reviewed` |  |
| 主管评为达到预期 | Met expectations | % | 满足条件的样本占比 | `met` | 最近一次复盘给出明确结论的方案中，评价为达到预期的占比。 |
| 生成报价 | Quotes | — | 合计 | `offers` |  |
| 成交报价 | Converted quotes | — | 合计 | `won` |  |
| 转化率 | Conversion | % | 满足条件的样本占比 | `conversion` | 本版生成且未撤回执行的报价中，客户同意且转单的比例。 |
| 客户拒绝 | Declined by customer | — | 合计 | `declined_quote` |  |
| 要求改价 | Repricing requests | — | 合计 | `amendments` |  |
| 成交后取消 | Cancelled after conversion | — | 合计 | `cancelled` |  |
| 按要求到达 | On-time arrival | % | 满足条件的样本占比 | `on_time` | 仅含有客户要求日和实际到达记录的未取消成交单票。 |
| 到达晚于要求 | Late arrivals | — | 合计 | `late` |  |
| 平均迟到天数 | Days late | 天 / days | 平均值 | `late_days` |  |
| 费用结清率 | Fully settled | % | 满足条件的样本占比 | `settled` | 有有效费用的未取消成交票中，全部开账结清的比例。含代收代付。 |
| 含预估或未清 | Jobs with open amounts or estimates | — | 合计 | `open_balance` |  |
| 创建跟进 | Tasks opened | — | 合计 | `tasks` |  |
| 已办结 | Completed tasks | — | 合计 | `completed` |  |
| 任务办结率 | Task completion | % | 满足条件的样本占比 | `completion` | 未撤回的任务中已办结的比例，办结不保证问题消除。 |
| 任务按期率 | Timely completion | % | 满足条件的样本占比 | `timely` | 按当前期限核对已办结任务。 |
| 平均处理用时 | Time to decision | h | 平均值 | `hours` |  |

[返回目录](#目录)

## intake

**收件分办 · Intake decisions**

按统一收件的登记日逐笔统计。仅含成功办理，不含预览和直接录入。分办决定保留原值，业务进度按当前事实更新。

可查看的岗位包括管理员、主管。

按**分办登记日**选取日期。

可按**办理用途**、当前用途、建议用途、选择结果、办理进度、负责人、原件形式、建议引擎分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **来件办理数** | Intake registrations | — | 按行计数 | `routed` | 按成功登记的记录计。同一封邮件可分别登记多份供应商凭据。 |
| 来件原件数 | Unique intake sources | — | 去重计数 | `originals` | 在当前范围内按整封邮件、文件或所粘贴文字的原始内容去重，分组不可相加。 |
| 有明确建议的办理数 | Registrations with a suggestion | — | 合计 | `offered` |  |
| 按建议分办数 | Accepted intake suggestions | — | 合计 | `adopted` |  |
| 来件改选数 | Intake overrides | — | 合计 | `changed` |  |
| 来件人工选择数 | Intake without a suggestion | — | 合计 | `manual` |  |
| 分办建议采纳率 | Intake adoption rate | % | 满足条件的样本占比 | `adoption` | 按建议办理数除以有明确建议的办理数，含改选，不含无建议的人工选择。采纳不说明判断正确。 |
| 多用途来件办理数 | Conflicting intake registrations | — | 合计 | `conflicts` |  |
| 含待核实表述的办理数 | Registrations with qualified wording | — | 合计 | `qualifiers` |  |
| 待续办来件数 | Open intake registrations | — | 合计 | `waiting` | 含待核委托、未办完通知、待匹配或待审批凭据、暂停及更正中账单和待核报付。冲回另列。 |
| 来件已核委托数 | Checked intake enquiries | — | 合计 | `enquiries` | 当前为已核、已报价或已成交的委托，不含归档。 |
| 承运通知改分差异数 | Notices on a different desk | — | 合计 | `rerouted` | 当前运输方式与登记时的办理用途不同。曾改分后又改回不计。 |
| 来件已执行通知数 | Intake notices acted on | — | 合计 | `notices` | 至少执行一项变更、实船登记或凭单签收即计一次，部分执行的通知也计入待续办。 |
| 来件已登签收凭单数 | Receipts recorded from notices | — | 合计 | `proofs` | 同一来件可关联多份凭单。不含手工登记及仅预览。 |
| 采用模型读取的凭单数 | Receipts using model readings | — | 合计 | `assisted` | 显式选用读取结果并已登记的凭单，包含核对后更正的记录。 |
| 人工更正的签收凭单数 | Receipts with corrections | — | 合计 | `corrected` |  |
| 来件完成交接数 | Handovers completed from notices | — | 去重计数 | `handovers` | 仅计本次凭单使对应委托收齐的交接，跨记录按委托去重。 |
| 来件完成末端签收票数 | Final deliveries from notices | — | 去重计数 | `deliveries` | 仅含凭单直接完成末端签收的单票。 |
| 来件应付入账数 | Intake payables posted | — | 合计 | `posted` | 只含当前有实效的已审批账单，含暂停和更正中，不含取消或作废。 |
| 来件已批贷项数 | Intake credits approved | — | 合计 | `credited` |  |
| 来件报付全额核销数 | Intake payments fully allocated | — | 合计 | `allocated` | 按当前有效核销金额等于报付金额的报付记录计。 |
| 来件报付部分核销数 | Intake payments partly allocated | — | 合计 | `partial` |  |
| 来件报付全额冲回数 | Intake payments reversed | — | 合计 | `reversed` | 已关联收款且现无有效核销金额的报付记录。 |

[返回目录](#目录)

## modeluse

**模型调用 · Model requests**

按本机构发起日统计授权请求。返回后仍需复核，不能据此判断采纳、业务成效或服务商扣费。

可查看的岗位包括管理员、主管、审计。

按**调用发起日**选取日期。

可按**调用目的**、响应状态、提交范围、模型版本、负责人分组。

| 指标 | Measure | 单位 | 汇总 | 字段 | 口径提示 |
| --- | --- | --- | --- | --- | --- |
| **模型调用次数** | Model requests | — | 按行计数 | `requests` | 通过本地核对并准备发送的次数，含尚无结果的请求。 |
| 模型响应通过核对次数 | Validated model responses | — | 合计 | `returned` | 返回时通过程序核对，仍需核实内容。 |
| 模型处理失败次数 | Failed model requests | — | 合计 | `failed` | 含连接失败、拒绝、无有效响应和返回格式错误。 |
| 模型来源变化次数 | Model requests with changed sources | — | 合计 | `stale` |  |
| 模型授权变化次数 | Model requests with changed access | — | 合计 | `restricted` |  |
| 模型尚无结果次数 | Model requests without a recorded result | — | 合计 | `pending` | 含尚未返回、进程中断或实例停写。 |
| 模型响应通过率 | Model response validation rate | % | 满足条件的样本占比 | `response_rate` | 通过核对的响应数除以有结果的请求数。失效结果计入分母。 |

[返回目录](#目录)
