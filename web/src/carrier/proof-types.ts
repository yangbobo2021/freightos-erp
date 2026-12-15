// SPDX-FileCopyrightText: 2026 yangbobo2021
export type Editable = "pieces" | "person" | "at"
export type Fact = Editable | "order" | "shipment" | "tracking" | "receipt"
export type Values = Partial<Record<Fact, string | number>>
export type Marks = Partial<Record<Fact, { section: number; line: number; quote: string; raw: string }>>
type Reference = { id: number; version: number; number: string; path: string }
export type Handover = Reference & {
  tracking: string
  carrier: string
  state: string
  purpose: string
  mode: string
  received: number
  expected: number
  last_at: string | null
  shipment: Reference & { stage: string }
}
export type Row = {
  key: string
  section: number
  line: number
  end: number
  table: boolean
  recorded?: boolean
  values: Values
  marks: Marks
  issues: string[]
  missing: Fact[]
  problem: string
  match: Handover | null
  lines: { quote: string; line: number }[]
}
export type Suggestion = {
  id: number
  version: number
  engine: string
  candidate: Row
  checks: Partial<Record<Fact, { status: string }>>
}
export type Edits = Partial<Record<Editable, string>>
export type Picked = { selected: boolean; edits: Edits; reason: string; reading?: Suggestion }
type Choice = {
  row: string
  order: number
  revision: number
  edits: Edits
  reason: string
  reading?: number
}
export type Data = { items: Choice[]; more: boolean; evidence: string }
export type Actual = {
  before: number
  after: number
  remaining: number
  stage: string
  row: string
  order: Handover
  receipt: string
  person: string
  at: string
  pieces: number
  original: Values
  marks: Marks
  reason: string
  edits: Edits
  reading: number | null
  evidence: string
}
export type Preview = {
  signature: string
  proposal: { more: boolean; unreviewed: boolean; entries: Actual[] }
}
export type Saved = {
  id: number
  row: string
  order: Handover
  receipt: string
  person: string
  pieces: number
  at: string
  actor: string
  recorded_at: string
  decision: Actual
  engine: string
  analysis: string
  billing: { currency: string; path: string }[]
}
export type Receipts = { rows: Row[]; posted: Saved[]; flags: string[]; enabled: boolean; limit: number }
