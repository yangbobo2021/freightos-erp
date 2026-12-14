// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Vocabulary } from "../movement"

export const decisions: Vocabulary = {
  adopted: ["按推荐执行", "Recommendation used"],
  override: ["人工改选", "Alternative chosen"],
  review: ["待确认", "In review"],
  reference: ["仅供核对", "Reference only"],
  superseded: ["已修订", "Revised"],
  declined: ["未采纳", "Declined"],
  withdrawn: ["已撤回", "Withdrawn"],
  unknown: ["未识别", "Unclassified"],
}
export const verdicts: Vocabulary = {
  aligned: ["达到预期", "Met expectations"],
  partial: ["部分达到", "Partly met"],
  missed: ["未达预期", "Missed expectations"],
  unknown: ["尚难判断", "Inconclusive"],
}
export const reasons: Vocabulary = {
  price: ["报价", "Price"],
  timing: ["时效", "Timing"],
  scope: ["服务范围", "Scope"],
  capacity: ["舱位", "Capacity"],
  service: ["履约", "Service"],
  documents: ["单证", "Documents"],
  payment: ["收付", "Settlement"],
  cost: ["成本", "Cost"],
  input: ["原始资料", "Source data"],
  other: ["其他", "Other"],
}
export const differences: Vocabulary = {
  buy: ["采购价", "Cost"],
  sell: ["销售价", "Sell"],
  carrier: ["承运人", "Carrier"],
  currency: ["币种", "Currency"],
  arrival: ["预计到达", "Estimated arrival"],
}

type Fields = { id: number; number: string }
type Prices = { buy: string; sell: string; margin: string }
type Day = string | null
type Balance = Fields & {
  direction: "AR" | "AP"
  currency: string
  amount: string
  balance: string | null
  state: string
  due: Day
  pass_through: boolean
}
export type Outcome = {
  run?: import("../prebill/data").Result
  bill?: import("./bills/data").Settlement
  selected: string
  decision: string
  feedback: string
  intended: Day
  plan: string
  engine: string
  margin?: {
    currency: string
    prior: string | null
    quoted: string | null
    current: string | null
    change: string | null
    difference: string | null
    active: boolean | null
  }
  task?: Fields & {
    issue: string
    active: boolean | null
    withdrawn: boolean
    completed: Day
    on_time: boolean | null
    overdue: boolean
    due: Day
    original_due: Day
  }
  quote?: Fields & {
    state: string
    carrier: string
    issued: Day
    answered: Day
    accepted: Day
    response: string
    original: (Prices & { carrier: string; currency: string; arrival: Day }) | null
    current: Record<string, Prices>
    differences: string[]
    successor: Fields | null
    estimated: Day
    requested: Day
  }
  job?: Fields & {
    stage: string
    stage_label?: [string, string]
    result: string
    delta: number | null
    forecast_delta: number | null
    requested?: Day
    estimated?: Day
    planned?: Day
    delivered: Day
    arrived: Day
  }
  source?: Fields & { state: string; reviewed: Day; edition: number }
  money?: {
    settled: boolean | null
    currencies: Record<string, Record<string, string>>
    rows: Balance[]
  }
}
export type Review = {
  id: number
  reviewer: string
  at: string
  verdict: string
  reason: string
  comment: string
  evidence: Outcome
  changed: boolean
}
export type Observation = {
  evidence: Outcome
  digest: string
  reviews: Review[]
  can_review: boolean
  version: number
}
