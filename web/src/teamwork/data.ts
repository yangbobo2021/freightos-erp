// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Role } from "../types"
import type { Vocabulary } from "../movement"

export type Person = { id: number; name: string; role: Role; username: string; active: boolean }
export type Seat = {
  member: number
  capacity: number
  active: boolean
  away_until: string | null
  person: Person
  reason: string
  open: number
}
export type Team = {
  id: number
  name: string
  version: number
  active: boolean
  number: string
  minutes: number
  urgent: number
  categories: string[]
  modes: string[]
  directions: string[]
  types: string[]
  seats: Seat[]
}
export type Settings = { teams: Team[]; people: Person[]; types: Vocabulary }
export type Item = {
  id: number
  version: number
  number: string
  title: string
  shipment: number | null
  job: string
  type: string
  link: string
  mode: string
  category: string
  direction: string
  customer: string
  owner: number | null
  team: number | null
  priority: string
  target: string
  created: string
  due: string
  applicable: boolean
}
export type Queue = { team: Team; results: Item[]; count: number; now: string }
export type Candidate = {
  member: number
  name: string
  role: Role
  reason: string
  open: number
  capacity: number
  job_owner: boolean
  customer_cases: number
  samples: number
  minutes: number | null
  at_risk: boolean | null
}
export type Suggestion = {
  case: Item
  operation: string
  candidates: Candidate[]
  preferred: number | null
  member: number | null
  manual: boolean
  changed: boolean
}
export type Plan = { results: Suggestion[]; count: number; manual: boolean; digest: string }
export type Picked = { task: number; version: number; member?: number }
export type Stats = {
  assigned: number
  accepted: number
  open: number
  pending: number
  moved: number
  cancelled: number
  overdue: number
  done: number
  within: number
  response: number | null
  responding: number
  total: number | null
  handling: number | null
  handled: number
}
export type Outcome = {
  id: number
  task: number
  title: string
  number: string
  member: number
  name: string
  assigned: string
  accepted: string | null
  replaced: string | null
  target: string
  completed: string | null
  state: string
  by_owner: boolean
  late: boolean
  response: number | null
  total: number | null
  handling: number | null
  method: string
  reason: string
  previous: number | null
}
export type Report = {
  start: string
  now: string
  count: number
  days: number
  results: Outcome[]
  totals: Stats
  members: (Stats & { member: number; name: string })[]
}
export type RecordView = {
  assigned: string
  basis: Suggestion
  by: number
  method: string
  reason: string
}

export const exclusions: Vocabulary = {
  inactive: ["账号或岗位停用", "Inactive account or role"],
  paused: ["暂停接单", "Paused"],
  away: ["停接期内", "Away"],
  role: ["岗位不符", "Role ineligible"],
  full: ["已满额", "At capacity"],
  author: ["需独立复核", "Independent review required"],
}
export const statuses: Vocabulary = {
  done: ["已办结", "Completed"],
  working: ["已接手", "Accepted"],
  pending: ["待接手", "Awaiting acceptance"],
  cancelled: ["取消或替代", "Cancelled or superseded"],
  moved: ["已转交", "Reassigned"],
}
export const methods: Vocabulary = {
  rule: ["节点自动分派", "Automatic"],
  suggested: ["按建议分派", "Suggested"],
  override: ["人工调整", "Adjusted"],
}
