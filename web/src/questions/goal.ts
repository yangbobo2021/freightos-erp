// SPDX-FileCopyrightText: 2026 yangbobo2021
type GoalMode = "auto" | "query" | "work" | "mail"
type Route = "answer" | "finance" | "freight" | "service" | "quote" | "job" | "inbox"

const billRef =
  /(?:^|[^a-z\d])(?:BI|VB)\d{7,20}(?![a-z\d])|(?:账单|发票|invoice|bill)\s*(?:号|编号|number|ref(?:erence)?)?\s*[#：:]?\s*["“「]/i
const serviceRef = /(?:^|[^a-z\d])(?:SR|CP)\d{7,20}(?![a-z\d])/i
const service =
  /工单|客户补件|交件进度|\b(?:service (?:cases?|requests?)|customer (?:documents?|files?|requests?))\b/i
const jobRef = /(?:^|[^a-z\d])S\d{7,20}(?![a-z\d])/i
const mailRef = /(?:^|[^a-z\d])E\d{7,20}(?![a-z\d])/i
const follow =
  /规划|跟进|拟好|行动|生成方案|处理异常|办理|制定|\b(?:plan|follow[ -]?up|resolve|prepare actions?)\b/i
const metrics =
  /票量|转化率|毛利率?|经营分析|账龄|逾期|准点率|本月|上月|最近\d+天|按运输方式|按客户|营业额|收付|实收|应收|应付|回款|催收|待办|业务账|锁账|结案|本周|业绩|报表|\b(?:revenues?|balances?|this month|last month|margin|conversion|forecast|outstanding|overdue|task|KPI|report|closeout|shipments by|by (?:mode|customer)|payments?|billed|profit|receivables?|payables?|aging|punctuality)\b/i
const reporting =
  /(?:^|\s)(?:measure|metric)\s*["“「]|^指标\s*["“「]|运营分析|^(?:[^·\n]{2,60})\s+·\s+[^·\n]{1,120}$|净(?:现金|资金)流|现金净流量|资金(?:流入|流出)|实付|净收款|净付款|收款额|付款额|预收款|预付款|核销额|按(?:起运|目的|货类|客户|承运人|线路|负责人)|航班数|采纳率|建议成效|收件分办|承运通知改分差异数|来件(?:办理数|原件数|人工选择数|改选数|分办数)|分办建议|待续办来件|待处理来件|intake (?:decisions?|registrations?|items?|adoption|overrides?|payables?|payments?|sources?)|未结行数|\b(?:on[- ]time (?:arrivals?|departures?)|metrics?|adoption rate|deposits?|net cash|cash flows?|cash (?:inflows?|outflows?|received|paid)|(?:customer|bank) receipts?|payment count|quote conversion|flight count|overdue tasks?|by (?:carrier|owner|destination|origin|lane))\b/i
const transport =
  /查件|查货|跟踪号|箱号|分单号|主单号|运单号|提单号|订舱号|客户参考号|航班进度|运输进度|\b(?:MAWB|HAWB|AWB|[MH]B\/?L|tracking|track|container|booking|waybill|bill of lading|client ref(?:erence)?)\b|^(?:\d{3}[- ]?\d{4} ?\d{4}|[a-z]{3}[ujz][- ]?\d{6}[- ]?\d|M\d{7,20})$/i
const enquiry =
  /询价|报价|委托|订舱|货名|品名|货物名称|\b(?:quotation|quote|cargo|enquiry|inquiry|RFQ|consignee|shipper)\b/i
const analysis =
  /[?？]|查一下|优先处理|查看|多少|最快|最便宜|哪些|怎么样|怎么办|怎么走|草拟客户|查询|运价对比|\b(?:who|how|where|which|what|when|compare|why|show|check|status|update|cheapest|fastest)\b/i

// A transport document or voyage reference can contain a valid-looking
// inbox, shipment, service or bill code. Ignore only that labelled field
// during automatic routing. Keep the unmodified source for every action.
const externalRef =
  /^([>\t ]*(?:[mh]\/?b\/?l|[mh]?\/?awb|voy(?:age)?|vessel|flight|flt|container|tracking|主提单|分提单|主运单|分运单|航空主运单|航空分运单|航次|船名|航班|箱号|跟踪号)(?:[ \t]?(?:no\.?|number|ref(?:erence)?|号|编号))?(?:[ \t]*[:#=][ \t]*|[ \t]+))["'“「]?[a-z0-9_\-./]+/gim

export function suggest(text: string, mode: GoalMode, desk: boolean): Route {
  const value = text.trim().normalize("NFKC")
  if (mode === "mail") return "quote"
  if (mode === "query") return "answer"
  const references = mode === "auto" ? value.replace(externalRef, "$1…") : value
  if (serviceRef.test(references)) return "service"
  if (billRef.test(references)) return "finance"
  if (jobRef.test(references) && service.test(value)) return "service"
  if (mode === "work")
    return jobRef.test(value) || !desk ? "job" : mailRef.test(value) ? "inbox" : "quote"
  if (jobRef.test(references)) return follow.test(value) ? "job" : "freight"
  if (mailRef.test(references) && desk) return "inbox"
  // Multi-line instructions can themselves include prices or tracking terms.
  if (desk && value.includes("\n") && enquiry.test(value)) return "quote"
  if (metrics.test(value) || reporting.test(value)) return "answer"
  if (
    transport.test(value) &&
    (!enquiry.test(value) || analysis.test(value) || /订舱号|客户参考号/.test(value))
  )
    return "freight"
  if (service.test(value) && !enquiry.test(value)) return "answer"
  if (!desk || (analysis.test(value) && !enquiry.test(value))) return "answer"
  return "quote"
}

export type { GoalMode }
