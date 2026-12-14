// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Vocabulary } from "../movement"
import type { T } from "../labels"

export type Cargo = {
  id: number
  version: number
  number: string
  customer_name: string
  goods: string
  reference: string
  origin: string
  destination: string
  mode: string
  direction: string
  category: string
  equipment: string
  quantity: number
  weight: string
  volume: string
  stage: string
  ready_on: string | null
  booking: string
  hbl: string
  quote: null | {
    id: number
    number: string
    carrier: string
    estimated_on: string | null
    requested: string | null
  }
  consol: null | {
    id: number
    number: string
    carrier: string
    etd: string
    eta: string
    cutoff: string | null
    flights?: { code: string; depart: string; arrive: string }[]
  }
}
export type Line = {
  job: Cargo
  deadline: string
  priority: boolean
  manual: string
  reason: string
}
export const selectJob = (job: Cargo): Line => ({
  job,
  deadline: "",
  priority: false,
  manual: "",
  reason: "",
})
export type Backlog = {
  rows: Cargo[]
  page: number
  total: number
  currency: string
  currencies: string[]
  limit: number
}
export type Fee = {
  unit?: string
  minimum?: string
  item: string
  party: string
  buy: string
  units: string
  rated?: { units: string; unit: string; threshold: string; higher: boolean; floor: boolean }
}
type Schedule = {
  origin: string
  destination: string
  mode: string
  service: string
  depart: string
  arrive: string
  calendar: string
  version: number
}
export type Offer = {
  id: number
  number: string
  pool: number
  carrier: string
  reference: string
  terms: string
  protected: boolean
  measure: string
  remaining: string
  reasons: string[]
  increment?: string
  divisor?: number
  basis?: string
  currency?: string
  revision?: number
  rate?: number
  rate_number?: string
  valid_until?: string
  valid_from?: string
  buy?: string
  difference?: string
  days_difference?: number
  shortfall?: string
  competing?: string[]
  joint_remaining?: string
  lines?: Fee[]
  projection?: {
    pool: string
    amount: string
    departure: string
    arrival: string
    days: number
    latest: string | null
    protected: string
    calendar: string
    schedule: Schedule[]
  }
  history?: {
    n: number
    runs: number
    risk: number | null
    late: number
    examples: { id: number; number: string; days: number }[]
  }
}
export type Assignment = Cargo & {
  deadline: string | null
  priority: boolean
  cheaper?: number
  choice: number | null
  status: string
  reason: string
  options: Offer[]
  ocean: null | { id: number; number: string }
  linehaul: null | { id: number; number: string }
}
export type Plan = {
  status: string
  strategy: string
  currency: string
  as_of: string
  stages: string[]
  rows: Assignment[]
  summary: {
    count: number
    requested: number
    priority: number
    buy: string
    unknown: number
    days: number
    pools: {
      id: number
      number: string
      reference: string
      carrier: string
      amount: string
      free: string
      measure: string
      protected: string
      after: string
      shared: string
    }[]
  }
}
export type Packet = { ticket: string; valid_seconds: number; proposal: Plan }
export const strategies: Vocabulary = {
  cost: ["采购成本优先", "Lowest buy"],
  speed: ["交付速度优先", "Fastest delivery"],
  reliability: ["到达可靠性优先", "Most reliable arrival"],
}
export const methods: Vocabulary = {
  optimal: ["已求得最优方案", "Optimal for these constraints"],
  feasible: ["已找到可行方案，尚未证明最优", "Feasible, optimality unproven"],
  timeout: ["计算超时，请缩小批次", "Timed out. Try a smaller batch."],
  empty: ["没有可分配的单票", "No eligible shipments"],
}
export const statuses: Vocabulary = {
  assigned: ["推荐", "Recommended"],
  pin: ["已指定", "Pinned"],
  skip: ["暂缓", "Deferred"],
  none: ["无适用协议", "No matching agreement"],
  blocked: ["未通过条件", "No eligible option"],
  contested: ["运力冲突", "Capacity conflict"],
  unresolved: ["未找到安排", "Unresolved"],
}
export const reasons: Vocabulary = {
  unrated: ["无生效协议价", "No approved rate"],
  expired: ["价表未生效或已过期", "Rate not currently active"],
  currency: ["币种不同", "Other currency"],
  split: ["空运分批或班次待确认", "Split load or unconfirmed flight"],
  carrier: ["集运承运人不符", "Different master carrier"],
  service: ["集运班期与协议冲突", "Service date conflict"],
  quoted: ["已成交报价指定了其他承运人", "Different carrier agreed on quote"],
  volume: ["需补充体积", "Missing volume"],
  weight: ["需补充毛重", "Missing gross weight"],
  inputs: ["请核对计价参数", "Check tariff inputs"],
  calendar: ["请核对计量及日历", "Check measure and calendar"],
  period: ["首程超出有效期", "Departure outside terms"],
  cutoff: ["货好日晚于截单", "Ready after cutoff"],
  deadline: ["预计交付过晚", "Misses deadline"],
  space: ["可用配额不足", "Not enough quota"],
  legs: ["固定分段与合同不符", "Booked legs differ from the contract"],
  delegated: ["与干线委托冲突", "Conflicts with linehaul order"],
  ocean: ["海运订舱待复核", "Review ocean booking"],
}
export const choice = (row: Assignment) => row.options.find((o) => o.id === row.choice)
export const jobInfo = (job: Cargo, t: T) =>
  [
    job.reference || job.hbl || job.booking,
    job.goods,
    job.quantity + " × " + job.equipment,
    job.weight && job.weight + " kg",
    job.volume && job.volume + " m³",
    job.ready_on ? t("货好 ", "Ready ") + job.ready_on : t("未定备货日", "Ready date open"),
  ]
    .filter(Boolean)
    .join(" · ")
export const direction = (n: string | number) =>
  Number(String(n).replaceAll(",", "")) > 0 ? "+" + n : String(n)

export function purchaseBasis(l: Fee, t: T) {
  const base = t("计量 ", "Base ") + l.units
  const rated = l.rated
  if (rated)
    return (
      base +
      t(" · 计费 ", " · Rated ") +
      rated.units +
      " × " +
      rated.unit +
      (rated.higher ? t(" · 采用较高起重档", " · Higher break") : "") +
      (rated.floor ? t(" · 最低价 ", " · Minimum ") + (l.minimum || "") : "")
    )
  return base + (l.unit ? " × " + l.unit : "") + (l.minimum ? t(" · 最低 ", " · Min. ") + l.minimum : "")
}
