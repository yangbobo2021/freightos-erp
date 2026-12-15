// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Receipts } from "./proof-types"
export type Mode = "air" | "ocean" | "pod"
export type Stage = "open" | "posted" | "dismissed"
export type Notice = {
  id: number
  version: number
  number: string
  mode: Mode
  subject: string
  sender: string
  filename: string
  owner: number
  owner_name: string
  author: string
  created_at: string
  updated_at: string
  state: Stage
  due_on: string
  late: boolean
  applied: number
}
export type Section = {
  kind: "body" | "subject" | "document" | "unread"
  text: string
  name: string
  checksum: string
  pages?: number
  scanned?: number
  engine?: string
  truncated?: boolean
  blank?: number[]
  uncertain?: number[]
  positions?: { page: number; offset: number; score: number; clipped: boolean }[]
}
type Line = { section: number; line: number; quote: string }
export type Reading = Line & {
  key: string
  index: number
  old: boolean
  raw: string
  value?: string
  day?: string
  problem: string
}
export type Reference = Line & { key: string; value: string; replacement: boolean }
export type Candidate = {
  id: number
  version: number
  number: string
  carrier: string
  service: string
  origin: string
  destination: string
  name: string
  plan: Record<string, string>
  match: string[]
  conflict: string[]
  disabled: boolean
  applied: boolean
  state: string
  to: string
}
export type Inputs = { hint: string; service_on: string }
export type Field = {
  key: string
  zone: string
  before: string
  options: Reading[]
  ambiguous: boolean
  suggested: number | null
}
export type Compare = {
  version: number
  target: Candidate
  fields: Field[]
  warnings: string[]
  alerts: Line[]
}
export type Choice =
  { method: "keep" } | { method: "source"; index: number } | { method: "manual"; value: string }
export type Command = {
  target: number
  revision: number
  operation: "reschedule" | "cancel"
  evidence: string
  reason: string
  choices: Record<string, Choice>
  more: boolean
  hint: string
  service_on: string | null
}
type Load = { pieces: number; weight: string; volume: string }
export type Booking = Load & {
  id: number
  number: string
  file: number
  master: string
  review: boolean
  rebook: boolean
  legs: {
    hop: number
    id: number
    code: string
    state: string
    origin: string
    destination: string
    partner: boolean
    changed: boolean
    cutoff: string
    depart: string
    arrive: string
    departed: boolean
    arrived: boolean
  }[]
  connections: {
    station: string
    incoming: string
    outgoing: string
    available: string
    minutes: number
    required: number
    cutoff_missed: boolean
    too_short: boolean
  }[]
}
type Ref = { id: number; number: string }
export type Job = Ref &
  Partial<Load> & {
    stage: string
    customer: string
    house?: string
    assignee: string
    booking?: number
    load?: number
    ready: string | null
    deadline: string | null
    delivery_by?: string | null
    last_arrival?: string | null
    office_zone?: string
    cutoff_day?: string | null
    ready_on?: string | null
    notices: (Ref & { state: string; topic: string; audience: string })[]
  }
export type Plan = {
  mode: Mode
  target: Candidate
  decisions: {
    key: string
    method: Choice["method"]
    before: string
    after: string
    source?: { section: number; line: number; raw: string; index: number }
    input?: string
  }[]
  operation: Command["operation"]
  evidence: string
  reason: string
  more: boolean
  warnings: string[]
  effect: {
    jobs: Job[]
    bookings?: Booking[]
    task_count: number
    replaces?: Ref[]
    affected?: { booking: Ref | null; papers: Ref[]; reports: number }
  }
}
export type Preview = { proposal: Plan; signature: string }
export type Action = {
  id: number
  at: string
  actor: string
  proposal: Plan
  result: {
    version: number
    tasks: (Ref & {
      shipment: string
      owner: number
      completed_at: string | null
      missing: boolean
      to: string
    })[]
  }
}
export type CallLine = Line & {
  index: number
  stage: "departed" | "arrived"
  port: string
  instant: string
  local: string
  problem: string
}
export type Sailing = {
  id: number
  version: number
  number: string
  path: string
  carrier: string
  reference: string
  mbl: string
  vessel: string
  voyage: string
  origin: string
  destination: string
  etd: string
  eta: string
}
export type VesselEvidence = { problem: string; rows: CallLine[]; booking: Sailing | null; zone: string }
export type CallPlan = {
  notice: string
  booking: Sailing
  line: CallLine
  units: { code: string; path: string }[]
  jobs: {
    id: number
    stage: string
    path: string
    number: string
    house: string
    customer: string
    change: boolean
  }[]
  source: string
  port: string
  zone: string
  evidence: string
  more: boolean
}
export type PostedCall = {
  id: number
  at: string
  event: number
  actor: string
  plan: CallPlan
  actual: string
  analysis: string
  tasks: { id: number; number: string; path: string; done: string | null; due: string }[]
}
export type Detail = Notice & {
  checksum: string
  reason: string
  can_scan: boolean
  sections: Section[]
  facts: { refs: Reference[]; fields: Reading[]; warnings: string[]; alerts: Line[] }
  options: {
    results: Candidate[]
    count: number
    limited: boolean
    unmatched: string[]
    multiple: string[]
    overflow: boolean
  }
  history: {
    action: string
    actor: string
    at: string
    detail: { reason?: string; mode?: string; owner?: string; due_on?: string; target?: string }
  }[]
  actions: Action[]
  calls: PostedCall[]
  pod: Receipts | null
  vessel: VesselEvidence | null
}
export const root = "carrier-notices"
export const path = (id: number) => root + "/" + id
