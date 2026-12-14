// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "../labels"

export type Quantity = { pieces: number; weight: string; volume: string }
export type Service = {
  id: number
  version: number
  number: string
  code: string
  carrier: string
  origin: string
  destination: string
  state: string
  cutoff: string
  depart: string
  arrive: string
}
export type Onward = Service & { available: Quantity; additional: Quantity; after: Quantity }
type Load = Quantity & {
  id: number
  house: string
  shipment: number
  number: string
  customer: string
  ready: string | null
  deadline: string | null
}
type Option = {
  operation: "check" | "replace"
  flights: number[]
  added: number[]
  late_days: number
  arrival: string
  new_carrier: boolean
  spare: number | null
  changes: number
}
export type Booking = Quantity & {
  id: number
  number: string
  state: string
  master: string
  file: number
  min_transfer: number
  origin: string
  destination: string
  flown: number
  after: string
  deadline: string | null
  ready: string | null
  legs: (Service & {
    progress: string
    hop: number
    actual_depart: string
    actual_arrive: string
    partner: boolean
  })[]
  loads: Load[]
  tasks: { id: number; number: string; actual: boolean }[]
  blocked: string
  excluded?: { cutoff: number; capacity: number; ready: number; carrier: number }
  limited?: boolean
  eligible?: number
  tested?: number
  choice?: Option
  shared?: number[]
}
export type Preference = "deadline" | "arrival" | "continuity"
export type Criteria = {
  days: number
  via: number
  priority: Preference
  same_carrier: boolean
  ids: number[]
}
export type Plan = {
  flight: Service
  rows: Booking[]
  proposed: number
  manifest: Onward[]
  scanned: number
  status: string
  window: Criteria & { earliest: string; latest: string; zone?: string }
}
export type Review = { proposal: Plan; ticket: string; valid_seconds: number }
type Entry = {
  booking: number
  number: string
  operation: string
  evidence: string
  version: number
  accept_late: boolean
  accept_carrier: boolean
}
export type Batch = {
  id: number
  number: string
  actor: string
  at: string
  flight: number
  decisions: Entry[]
}
export type Detail = Batch & { proposal: Plan }
export type Board = {
  flight: Service
  waiting: Booking[]
  history: Batch[]
  total: number
  page: number
  limit: number
}
export function apiPath(id: number) {
  return "flight-recovery/" + id
}
export function url(id: number, record?: number) {
  return "/" + apiPath(id) + (record ? "/" + record : "")
}
export const policies = (t: T) => ({
  deadline: t("照顾客户交期", "Meet deadlines"),
  arrival: t("尽早到达", "Earlier arrival"),
  continuity: t("少改航段", "Fewer changes"),
})
export const strategy = (t: T) => ({
  deadline: t(
    "优先让更多有交期的订舱按时抵达，再比较总到达时间。",
    "Prefer more on-time commitments, then earlier arrivals overall.",
  ),
  arrival: t(
    "优先缩短总到达时间，再减少航段调整。",
    "Prefer earlier arrivals overall, then fewer changes.",
  ),
  continuity: t(
    "优先减少航段调整，再比较总到达时间。",
    "Prefer fewer changed sectors, then earlier arrivals overall.",
  ),
})
export const issue = (t: T, kind: string) =>
  (
    ({
      partner: t(
        "代理订舱，请在原订舱核实代理回执。",
        "Agent booking. Check the agent’s reply on the booking.",
      ),
      physical: t(
        "已有配载或收运，先在原订舱核对实物。",
        "Cargo packed or accepted. Check custody on the booking first.",
      ),
      incident: t("有未解决的货差，先核对差异记录。", "Resolve open cargo discrepancies first."),
      multiple: t(
        "涉及多次不同航班的变更，请逐笔核对。",
        "Changes across several flights. Review individually.",
      ),
      closed: t("档案、分单或业务状态需要人工核对。", "Check the air file, house or shipment status."),
      routes: t(
        "当前条件下未找到完整路径。可放宽时间或核实其他承运人。",
        "No full route under these conditions. Extend the window or check other carriers.",
      ),
      capacity: t(
        "所选组合中余舱不足，保留原安排待处理。",
        "Other bookings need the same space. This one stays open.",
      ),
      unassigned: t(
        "当前组合未覆盖此订舱，可缩小范围重算。",
        "Not selected in this solution. Recalculate a smaller group.",
      ),
      timeout: t("计算时间不足，请缩小范围重试。", "The search timed out. Narrow the scope and retry."),
    }) as Record<string, string>
  )[kind] || kind
export function quantity(t: T, q: Quantity) {
  return q.pieces + " " + t("件", "pcs") + " · " + q.weight + " kg · " + q.volume + " m³"
}
