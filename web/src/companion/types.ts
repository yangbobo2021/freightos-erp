// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Decision, Followup, Ref, RateOffer } from "../types"
import type { Proof } from "../questions/proof"

export type Scope = "global" | "view" | "record" | "task"
export type Pointer = { kind: string; id: number; version?: number }
export type Observation = Pointer & {
  changed: boolean
  then: Facts
  current: Facts
  originals: { uid: string; filename: string; sha256: string }[]
  seal: string
}
export type Facts = Record<string, unknown>
export type Delta = Record<string, [unknown, unknown]>
export type Pair = [string, string]
export type Definition = {
  mark?: "exceptions" | "none"
  where?: Facts
  metrics?: string[]
  chart?: string
  as_of?: string
  concept?: { id: number; version: number }
  valuation?: { sheet: number; currency: string; valuation_on: string }
  calculations?: { key: string; title: string; op: string; left: string; right: string }[]
}
export type Bookmark = { uid: string; version: number; snapshot?: number }
export type View = {
  destination?: string
  library?: Bookmark
  route?: string
  kind?: string
  filters?: Record<string, string | number | boolean>
  columns?: string[]
  sort?: string[]
  group?: string[]
  visible?: Pointer[]
  selected?: Pointer[]
  highlight?: Pointer[]
  evidence?: Pointer[]
  layout?: "table" | "cards" | "chart" | "record"
  definition?: Definition
}
export type Draft = {
  question?: string
  note?: string
  action?: string
  target?: number | null
  version?: number | null
  arguments?: Facts
  purpose?: string
}
export type Statement = {
  owner?: number
  owner_name?: string
  charge?: number
  charge_number?: string
  shipment?: number
  shipment_number?: string
  shipment_version?: number
  party?: string
  currency?: string
  direction?: string
  amount?: string
  item?: string
  reference?: string
  outstanding?: string
  origin?: string
  destination?: string
  totals?: Record<string, Record<string, string>>
}
export type Change = {
  statement?: Statement
  kind: string
  resource: string
  id?: number
  number?: string
  effect: string
  changes: Delta
}
export type Proposal = {
  sources_changed?: boolean
  uid: string
  fingerprint: string
  action: string
  expires_at: string
  status: string
  impact: Change[]
  result?: { number?: string; id?: number }
  operation?: string
}
export type Parameter = {
  key: string
  title: Pair
  type: string
  required: boolean
  choices?: string[]
  nullable?: boolean
  max_length?: string
}
export type Contract = {
  code: string
  kind: string
  title: Pair
  current?: number
  prerequisite: Pair
  approval: string
  parameters: Parameter[]
  target: boolean
}
export type Interaction = {
  level: number
  view: View
  draft?: Draft
  form?: { contract: Contract; diff: { key: string; before: unknown; after: unknown; known: boolean }[] }
}
export type Summary = {
  uid: string
  version: number
  scope: Scope
  title: string
  state: "active" | "done"
  owner: number
  updated_at: string
  step: number
  count: number
}
export type Turn = {
  sequence: number
  at: string
  role?: string
  actor?: string
  kind: string
  instruction?: string
  answer?: Answer
  proposal?: string
  operation?: string
  references?: Observation[]
  restricted?: boolean
  snapshot?: { draft: Draft; view: View; step: number; steps: string[] }
}
export type Thread = Summary & {
  view_restricted?: boolean
  draft: Draft
  steps: string[]
  view: View
  proposal?: string
  references: Observation[]
  turns: Turn[]
  more: boolean
}
export type ModelAttempt = {
  id?: number
  provider: string
  model: string
  scope: string
  purpose: string
  status: "returned" | "failed"
  failure?: string
  stage?: string
  diagnostic?: string
  usage?: { input: number; output: number }
  elapsed_ms?: number
  estimate?: { amount: string; currency: string }
}
export type Capability = {
  key: string
  title: string
  category: "term" | "path" | "action"
  to: string
  route?: string[]
  condition?: string
  effect?: string
  source?: string
  meaning?: string
  step?: string
  revision: string
  changed?: "record" | "version" | "explicit"
  entry_only?: boolean
  related?: boolean
  summary?: string
  impact?: { label: string; before: string; after: string; to?: string }[]
  record?: string
  version?: number
  issue?: string
  restricted?: boolean
  selection_required?: boolean
  document?: string
}
export type Goal = {
  kind: string
  parts: number[]
  status: "pending" | "grounded" | "conversation" | "blocked"
  subject: string
  text: string
  cards: Capability[]
  navigation?: View
  destinations?: { title: string; view: View }[]
  note?: string
  reviewed?: boolean
  reads: { tool: string; text: string; title: string; to: string; index: number }[]
}
export interface Answer {
  moved?: boolean
  review_failed?: boolean
  guidance?: { kind: string; options: { key: string; title: string }[] }
  model_call?: ModelAttempt
  model_calls?: ModelAttempt[]
  agent?: {
    version?: number
    goals?: Goal[]
    choices?: { key: string; title: string }[]
    pending?: number
    tool: string
    facets?: string[]
    proposed?: string[]
    now: string
    weekday: string
    zone: string
    shared_counts: boolean
    steps: { tool: string; title: string }[]
    supplements?: { tool: string; text: string }[]
  }
  proof?: Proof
  offers: RateOffer[]
  mode: string
  followups: Followup[]
  answer: string
  sources: (Decision | Ref)[]
  work: Summary
  interaction?: Interaction
  suggestion?: { phrase: string; title: string; question: string } | null
  degraded?: boolean
  level?: number
}
export type Entry = { query: string; data?: Answer; error?: string }
export type Tab = "chat" | "work" | "history" | "evidence"
export const same = (a: Pointer, b: Pointer) => a.id === b.id && a.kind === b.kind
export function identify(values: Facts, ref: Pointer) {
  return String(
    values.number ||
      values.name ||
      values.code ||
      values.title ||
      values.filename ||
      ref.kind + " #" + ref.id,
  )
}
export function pagePath(r: Pointer) {
  if (
    [
      "shipments",
      "consols",
      "containers",
      "tasks",
      "quotes",
      "customers",
      "inbox",
      "documents",
      "charges",
      "bills",
      "rates",
      "remittances",
      "payables",
      "carrier-notices",
      "funds",
    ].includes(r.kind)
  )
    return "/" + r.kind + "/" + r.id
  if (r.kind === "briefs") return "/studio/" + r.id
  if (
    [
      "air-files",
      "air-bookings",
      "ocean-bookings",
      "flights",
      "air-incidents",
      "air-units",
      "ocean-bills",
      "sea-units",
      "sea-claims",
      "carrier-orders",
    ].includes(r.kind)
  )
    return "/work/" + r.kind + "/" + r.id
}
