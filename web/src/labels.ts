// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Kind, Lang, Role, Ports } from "./types"
export type T = (zh: string, en: string) => string
export const labels: Record<Kind, [string, string]> = {
  shipments: ["单票业务", "Shipments"],
  consols: ["集运管理", "Consolidations"],
  containers: ["集装箱", "Containers"],
  customers: ["客户管理", "Customers"],
  rates: ["运价中心", "Rates"],
  quotes: ["报价管理", "Quotes"],
  inbox: ["委托收件箱", "Inbox"],
  documents: ["单证中心", "Documents"],
  tasks: ["任务中心", "Tasks"],
  charges: ["费用结算", "Billing"],
  rules: ["流程规则", "Workflows"],
  audit: ["审计日志", "Audit log"],
}
export const nouns: Record<Kind, [string, string]> = {
  shipments: ["单票", "shipment"],
  consols: ["集运", "consolidation"],
  containers: ["货柜", "container"],
  customers: ["客户", "customer"],
  rates: ["运价", "rate"],
  quotes: ["报价", "quote"],
  inbox: ["委托", "enquiry"],
  documents: ["单证", "document"],
  tasks: ["任务", "task"],
  charges: ["费用", "charge"],
  rules: ["规则", "rule"],
  audit: ["日志", "event"],
}
export const roles: Record<Role, [string, string]> = {
  admin: ["管理员", "Admin"],
  manager: ["主管", "Manager"],
  ops: ["操作", "Operations"],
  sales: ["销售", "Sales"],
  finance: ["财务", "Finance"],
  viewer: ["只读", "Viewer"],
  service: ["客服", "Customer service"],
  pricing: ["定价", "Pricing"],
  customs: ["关务", "Customs"],
  warehouse: ["仓储", "Warehouse"],
  counter: ["盘点员", "Stock counter"],
  driver: ["司机", "Driver"],
  handler: ["搬运员", "Material handler"],
  gate: ["门岗", "Gate clerk"],
  dispatch: ["运输调度", "Dispatch"],
  accountant: ["会计", "Accounting"],
  auditor: ["审计", "Audit"],
  hr: ["人事", "People"],
}
export const leads: Role[] = ["admin", "manager"]
export const commercial: Role[] = [...leads, "sales", "finance", "accountant", "auditor", "pricing"]
export const sales: Role[] = [...leads, "sales", "pricing"]
export const ops: Role[] = [...leads, "ops"]
export const desk: Role[] = [...ops, "sales", "service", "pricing"]
export const finance: Role[] = [...leads, "finance", "accountant"]
export const staff: Role[] = [...desk, "finance", "accountant", "warehouse", "dispatch", "customs"]
export const auditors: Role[] = [...leads, "auditor"]
export const writers: Record<Kind, Role[]> = {
  shipments: desk,
  consols: ops,
  containers: ops,
  customers: desk,
  rates: sales,
  quotes: sales,
  inbox: desk,
  documents: [...desk, "warehouse", "dispatch", "customs"],
  tasks: staff,
  rules: leads,
  charges: finance,
  audit: [],
}
export const stages: Record<string, [string, string]> = {
  draft: ["待订舱或预报", "Awaiting booking or pre-alert"],
  booked: ["已订舱或预报", "Booked or pre-alerted"],
  loaded: ["已装载", "Loaded"],
  cleared: ["已放行", "Goods released"],
  departed: ["运输中", "In transit"],
  arrived: ["已到达", "Arrived"],
  released: ["目的地已放行", "Destination release"],
  delivered: ["已签收", "Delivered"],
  closed: ["已结案", "Closed"],
  undelivered: ["未交付结案", "Closed without delivery"],
  cancelled: ["已取消", "Cancelled"],
}
export const terminalStage = (stage: string) => ["closed", "undelivered", "cancelled"].includes(stage)
export const activeStages = Object.fromEntries(
  Object.entries(stages).filter(([key]) => !terminalStage(key)),
)
export const states: Record<string, [string, string]> = {
  ...stages,
  draft: ["待审批", "In review"],
  approved: ["已批准", "Approved"],
  rejected: ["已退回", "Returned"],
  won: ["已成交", "Won"],
  void: ["已作废", "Voided"],
  new: ["待处理", "New"],
  reviewed: ["已核对", "Checked"],
  quoted: ["已报价", "Quoted"],
  archived: ["已归档", "Archived"],
  estimated: ["预估", "Estimate"],
  invoiced: ["待核销", "Unsettled"],
  paid: ["已结清", "Settled"],
  overdue: ["已逾期", "Overdue"],
  active: ["启用中", "Active"],
  off: ["已停用", "Disabled"],
  pending: ["待复核", "Pending"],
  verified: ["已复核", "Verified"],
  returned: ["已释放", "Released"],
  assigned: ["在用", "Assigned"],
  expired: ["已过期", "Expired"],
  todo: ["待办", "Open"],
  done: ["已完成", "Done"],
  high: ["紧急", "High"],
}
export const documents: Record<string, [string, string]> = {
  invoice: ["商业发票", "Commercial invoice"],
  packing: ["装箱单", "Packing list"],
  hbl: ["分提单", "House B/L"],
  mbl: ["主提单", "Master B/L"],
  booking: ["订舱确认", "Booking"],
  si: ["补料单", "Shipping instructions"],
  pod: ["签收证明", "Proof of delivery"],
  other: ["其他", "Other"],
}
export const costStages: Record<string, [string, string]> = {
  unclassified: ["未分类", "Unclassified"],
  origin: ["起运地", "Origin"],
  carriage: ["干线运输", "Main carriage"],
  destination: ["目的地", "Destination"],
  other: ["其他费用", "Other charges"],
}
export const fields: Record<string, [string, string]> = {
  cost_stage: ["费用发生环节", "Charge stage"],
  origin: ["起运地", "Origin"],
  destination: ["目的地", "Destination"],
  equipment: ["装载单元", "Equipment"],
  quantity: ["单元数量", "Units"],
  category: ["货物类型", "Cargo type"],
  mode: ["运输方式", "Mode"],
  basis: ["计费方式", "Rate basis"],
  divisor: ["折重除数 (cm³/kg)", "Divisor (cm³/kg)"],
  increment: ["进位单位", "Round up to"],
  minimum_buy: ["最低买价", "Min. buy"],
  minimum_sell: ["最低卖价", "Min. sell"],
  direct: ["直单，无分运单", "Direct shipment without house bill"],
  ready_on: ["货好日期", "Ready date"],
  deliver_by: ["客户要求到达日", "Requested arrival"],
  estimated_on: ["预计到达日", "Estimated arrival"],
  customer_terms: ["对客服务条款", "Customer-facing terms"],
  packages: ["件数", "Packages"],
  weight: ["毛重 (kg)", "Weight (kg)"],
  volume: ["体积 (m³)", "Volume (m³)"],
  goods: ["品名", "Commodity"],
  shipper: ["发货人", "Shipper"],
  consignee: ["收货人", "Consignee"],
  incoterm: ["贸易条款", "Incoterm"],
  hbl: ["分单号", "House B/L"],
  number: ["编号", "Reference"],
  customer: ["客户", "Customer"],
  carrier: ["承运人", "Carrier"],
  currency: ["币种", "Currency"],
  buy: ["买入单价", "Buy / unit"],
  sell: ["销售单价", "Sell / unit"],
  valid_until: ["有效期至", "Valid until"],
  valid_from: ["生效日期", "Effective date"],
  transit_days: ["运输天数", "Transit days"],
  owner: ["负责人", "Assignee"],
  team: ["经办团队", "Handling team"],
  auto_assign: ["按可接数量自动分派", "Auto-assign within capacity"],
  name: ["名称", "Name"],
  local_name: ["本地名称", "Local name"],
  parent: ["上级单位", "Parent organisation"],
  registration: ["登记号", "Registration no."],
  phone_country: ["电话地区", "Phone region"],
  international: ["国际号码", "International phone"],
  relations: ["业务角色", "Business roles"],
  segments: ["分组", "Groups"],
  aliases: ["别名", "Aliases"],
  locale: ["语言偏好", "Language preference"],
  language: ["工作语言", "Working language"],
  value: ["数值", "Value"],
  email: ["电子邮箱", "Email"],
  username: ["用户名", "Username"],
  notes: ["备注", "Notes"],
  reference: ["参考号", "Reference"],
  consol: ["关联集运", "Consolidation"],
  booking: ["订舱号", "Booking ref."],
  shipment: ["单票", "Shipment"],
  vessel: ["船名", "Vessel"],
  voyage: ["航次", "Voyage"],
  mbl: ["主单号", "Master B/L"],
  cutoff: ["截关日期", "Cut-off"],
  etd: ["预计离港", "ETD"],
  eta: ["预计到港", "ETA"],
  party: ["往来单位", "Counterparty"],
  item: ["费用项目", "Charge"],
  direction: ["收付", "Side"],
  amount: ["金额", "Amount"],
  issue_on: ["账单日期", "Issue date"],
  due_on: ["到期日期", "Due date"],
  invoice: ["账单号", "Invoice ref."],
  code: ["箱号", "Container no."],
  seal: ["封号", "Seal"],
  state: ["状态", "Status"],
  stage: ["阶段", "Stage"],
  contact: ["联系人", "Contact"],
  phone: ["电话", "Phone"],
  address: ["地址", "Address"],
  terms_days: ["账期（天）", "Payment terms (days)"],
  title: ["标题", "Title"],
  priority: ["优先级", "Priority"],
  active: ["启用", "Active"],
  offset_days: ["节点偏移天数", "Offset (days)"],
  subject: ["主题", "Subject"],
  sender: ["发件人", "From"],
  body: ["正文", "Message"],
  kind: ["单证类型", "Document type"],
  filename: ["文件名", "Filename"],
  evidence: ["凭据或说明", "Evidence / reference"],
  reason: ["原因", "Reason"],
  paid_on: ["收付日期", "Payment date"],
  note: ["说明", "Note"],
  resolution: ["处理结果", "Resolution"],
  occurred_on: ["实际日期", "Event date"],
  password: ["密码", "Password"],
}
export const port = (ports: Ports, lang: Lang, key: string) => ports[key]?.[lang] || key
let currencyPlaces: Record<string, { precision: number }> = {}
export function setCurrencyPlaces(currencies?: Record<string, { precision: number }>) {
  currencyPlaces = currencies || {}
}
export const precision = (code: string) =>
  currencyPlaces[code]?.precision ??
  new Intl.NumberFormat("en", {
    style: "currency",
    currency: /^[A-Z]{3}$/.test(code) ? code : "USD",
  }).resolvedOptions().maximumFractionDigits ??
  2
export function money(n: string | number, code?: string) {
  const text = String(n)
  if (/^-?\d+(\.\d+)?$/.test(text)) {
    const [whole, decimal = ""] = text.split(".")
    const significant = decimal.replace(/0+$/, "").length
    const size = Math.max(significant, code ? precision(code) : decimal.length === 3 ? 3 : 2)
    return (
      BigInt(whole)
        .toLocaleString("en-US")
        .replace(/^0$/, text.startsWith("-") ? "-0" : "0") +
      (size ? "." + decimal.slice(0, size).padEnd(size, "0") : "")
    )
  }
  return Number(n).toLocaleString("en-US", {
    minimumFractionDigits: code ? precision(code) : 2,
    maximumFractionDigits: 3,
  })
}
export const count = (n: string | number) =>
  Number(n).toLocaleString("en-US", { maximumFractionDigits: 2 })
let officeZone = "Asia/Shanghai"
export function setOfficeZone(zone: string) {
  try {
    new Intl.DateTimeFormat("en", { timeZone: zone })
    officeZone = zone
  } catch {
    officeZone = "UTC"
  }
}
export function day(offset = 0) {
  const local = new Intl.DateTimeFormat("sv-SE", { timeZone: officeZone }).format(new Date())
  return new Date(Date.parse(local + "T00:00:00Z") + offset * 86400000).toISOString().slice(0, 10)
}
export function timestamp(value: string) {
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: officeZone,
    dateStyle: "short",
    timeStyle: "short",
  }).format(new Date(value))
}
export function dateShort(s: string | null | undefined) {
  return s?.slice(5, 10).replace("-", "/") || "—"
}
