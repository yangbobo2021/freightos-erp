// SPDX-FileCopyrightText: 2026 yangbobo2021
import type {
  Row,
  Lang,
  RatedWeight,
  QuotaBasis,
  SourceValue,
  ProviderCheck,
  TableNote,
  Recall,
  HistoryScope,
} from "./types"
import type { Vocabulary } from "./movement"
export type Strategy = "balanced" | "speed" | "cost" | "reliability"
export type Performance = {
  n: number
  late: number
  risk: number | null
  runs?: number
  weighted_late?: number
  examples: { id: number; number: string; days: number; n?: number; late?: number }[]
}
export type Offer = {
  key: string
  rate_id: number
  contract?: QuotaBasis
  services?: { item: string; buy: string; sell: string; units: string }[]
  number: string
  version: number
  carrier: string
  basis: string
  increment: string
  divisor: number
  unit_buy: string
  unit_sell: string
  valid_until: string
  minimum_buy: string
  minimum_sell: string
  item: string
  currency: string
  rated?: RatedWeight
  units: string
  sell: string
  buy: string
  margin: string
  arrival: string
  days: number
  eligible: boolean
  recommended: boolean
  frontier: boolean
  extra_cost?: string
  extra_days?: number
  performance: Performance
}
export type Choice = {
  key: string
  type: "quote" | "followup" | "collect" | "finance"
  reference?: string
  recommended: boolean
  title?: [string, string]
  notes?: string
  priority?: string
  owner?: number
  code?: string
  due_on?: string
  task?: number
}
export type ReportOrigin = {
  scope: Record<string, string>
  labels: { report: string; metric: string; day: string; group: string }
  segment: string
  report_day: string
  page: number
  flags: string[]
  reference: string | null
  age: number | null
  today: string
  time_zone: string
  digest: string
  selected: number
  count: number
}
export function planLink(path: string, focus?: string | null) {
  return focus ? path + "?follow=" + encodeURIComponent(focus) : path
}

export type Prompt = {
  profit_currency?: string
  followup_origin?: ReportOrigin
  as_enquiry?: boolean
  bill?: number
  text?: string
  customer?: number | null
  shipment?: number
  source?: number
  deadline?: string | null
  lang?: Lang
  strategy?: Strategy | ""
  fields?: Record<string, string>
  use_history?: boolean
  reading?: number
}
export type Proposal = {
  stage_label?: [string, string]
  margin?: import("./margin").Margin | null
  facts: Record<string, string>
  customer?: { id: number; version?: number; name: string; method?: string } | null
  source?: {
    id: number
    number: string
    version: number
    state?: string
    subject?: string
    excerpt?: string
    latest?: { subject: string; body: string; sender: string; edition: number }
    sender?: string
  }
  objective?: {
    strategy: Strategy
    source: string
    signals: string[]
    learning?: {
      strategy: Strategy | null
      basis: "arrival" | "mixed" | "feedback"
      window: number
      threshold: number
      minimum: number
      limit: number
      support: number
      samples: number
      observed: number
      late: number
      confirmed: number
      adverse?: number
      withheld?: number
      votes?: Record<string, number>
      excluded: number
      references: { id: number; number: string; basis: string }[]
    } | null
    history?: { strategy: Strategy; examples: string[]; samples: number }
  }
  conditional?: string
  start?: string
  deadline?: string
  missing?: string[]
  questions?: Partial<Record<Lang, string>>
  conflicts?: string[]
  changes?: Record<string, [string | null, string | null]>
  sources?: Record<string, string>
  source_values?: Record<string, SourceValue[]>
  model_checks?: Record<string, ProviderCheck>
  table_notes?: TableNote[]
  sheet_sources?: Record<string, { source: string; digest: string }[]>
  offers?: Offer[]
  unrated?: number
  alternatives_missing?: string[]
  hints?: Record<string, string>
  reading?: string
  memory?: Recall | null
  history_scope?: HistoryScope | null
  engine: string
  day: string
  block: string
  actions: Choice[]
  task?: { id: number; number: string }
  performance?: Performance
  summary?: string
  draft?: string
  next?: string
}
export interface BriefRow extends Row {
  kind: "quote" | "job" | "bill" | "prebill"
  run: number | null
  bill: number | null
  payout: number | null
  collection: number | null
  state: string
  author: string
  reviewer: string
  priced: boolean
  title: string
  action: string
  outcome: string
  quote: number | null
  task: number | null
  quote_number: string
  quote_state: string
  task_number: string
  task_complete: boolean
  enquiry: number | null
  shipment: number | null
  previous: number | null
  actor: number
  customer: number | null
  selected_at: string | null
  settled_at: string | null
}
export interface Brief extends BriefRow {
  assignment: import("./outcomes/referrals").Assignment
  assessed: boolean
  reuse_preference: boolean
  brief: Proposal
  instruction: string
  inputs: Prompt
  replacement_id: number | null
  feedback: string
  rationale: string
}
export type Signals = {
  queue: {
    id: number
    type: "shipment" | "source" | "operation"
    link?: string
    mine?: boolean
    priority?: string
    label: string
    kind: string
    number: string
    due?: string
  }[]
  activity: Record<string, number>
}
export const strategies: Vocabulary = {
  balanced: ["兼顾成本与时效", "Cost and time"],
  cost: ["成本优先", "Lowest cost"],
  speed: ["时效优先", "Fastest"],
  reliability: ["准点优先", "On-time history"],
}
export const briefStates: Vocabulary = {
  reference: ["仅供核对", "Reference only"],
  review: ["待确认", "In review"],
  done: ["已执行", "Applied"],
  superseded: ["已修订", "Revised"],
  declined: ["未采纳", "Declined"],
  withdrawn: ["已撤回", "Withdrawn"],
}
export const blocks: Vocabulary = {
  model_review: [
    "请在「修订并重算」中核对模型提出的取值，再进行比价。",
    "Resolve the AI suggestions in Revise plan before comparing rates.",
  ],
  loadsheet: [
    "请先在委托中核实装箱资料及报价所用的件重尺。",
    "Review the packing sheet and pricing totals in the inbox first.",
  ],
  amendment: ["委托已补件。请核对回复后再比价。", "Review new evidence in the inbox before repricing."],
  conflict: [
    "同一字段有不同取值。请先在收件箱逐项确认。",
    "Resolve conflicting source values in the inbox.",
  ],
  existing: [
    "这封委托已有报价，请打开来源核对。",
    "An active quote already exists. Review the enquiry.",
  ],
  missing: ["需要补全资料才能比较运价。", "Complete the missing information to compare rates."],
  desk: [
    "当前岗位可登记委托并跟进。报价由商务岗位处理。",
    "Log an enquiry and follow up. Commercial staff handle pricing.",
  ],
  lane: ["起讫地点或装载单元不匹配，请核对。", "Review the route and equipment for this mode."],
  narrow: [
    "可选费率超过 500 条，请先整理适用费率。",
    "More than 500 rates matched. Review the applicable rates.",
  ],
  capacity: [
    "可选方案受合同日期、剩余配额或交付期限限制。",
    "No available offer fits the service window, remaining capacity and deadline.",
  ],
  rates: ["没有找到在计划日期可用的匹配运价。", "No matching offer valid through the planning date."],
  deadline: ["现有方案均不能满足到达期限。", "No offer meets the arrival deadline."],
  clear: [
    "暂无新的行动建议。可查看单票或处理现有任务。",
    "No new action is needed. Review the job or existing tasks.",
  ],
}
export const kinds: Vocabulary = {
  action: ["专业作业", "Operation"],
  eta: ["到达待核", "Arrival due"],
  cutoff: ["临近截点", "Cut-off"],
  mismatch: ["单证差异", "Conflict"],
  mail: ["委托", "Enquiry"],
}
export const origins: Vocabulary = {
  source: ["来源记录", "Record"],
  loadsheet: ["装箱验算", "Packing totals"],
  text: ["委托原文", "Source"],
  memory: ["历史参考", "History"],
  user: ["人工核定", "Operator"],
  model: ["模型建议", "Model"],
  match: ["名称或邮箱", "Name / email"],
  history: ["客户偏好", "Preference"],
  ambiguous: ["目标待核实", "Confirm objective"],
  instruction: ["业务目标", "Instruction"],
  default: ["默认策略", "Default"],
}
