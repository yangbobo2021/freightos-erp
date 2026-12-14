// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "../labels"
import type { SourceLine } from "./data"

export type Basis =
  "estimate" | "weight" | "volume" | "pieces" | "chargeable" | "wm" | "equal" | "manual"
export const bases = (t: T): Record<Basis, string> => ({
  estimate: t("原预估金额", "Estimates"),
  weight: t("毛重 kg", "Gross kg"),
  volume: t("体积 m³", "Volume m³"),
  pieces: t("件数", "Pieces"),
  chargeable: t("空运计费重量 kg", "Air chargeable kg"),
  wm: t("海运计费吨 W/M", "Ocean W/M"),
  equal: t("按票均分", "Equally per shipment"),
  manual: t("逐票指定金额和税额", "Enter gross and tax"),
})
export const reasons = (t: T) => ({
  exact: t("费用名相符", "Item match"),
  history: t("已复核历史对应", "Previously matched"),
  closed: t("单票已结案", "Job closed"),
  held: t("预估已占用", "Estimates reserved"),
  missing: t("没有可用预估", "No available estimate"),
  conflict: t("多项相似，请核实", "Similar charges. Review required"),
  choose: t("需选择费用", "Check charges"),
})
type State = keyof ReturnType<typeof reasons>
type Measures = { pieces: number | null; weight: string; volume: string }
type Estimate = {
  id: number
  number: string
  version: number
  item: string
  party_id: number | null
  estimate: string
}
export type Job = {
  id: number
  number: string
  house: string
  customer: string
  measures: Measures
  options: Estimate[]
  reason: State
  held: number
  suggested: number | null
}
type Shared = {
  line: number
  source: SourceLine
  group: {
    id: number
    number: string
    mode: string
    origin: string
    destination: string
    master: string
  }
  history: { counts: Partial<Record<Basis, number>>; basis: Basis | ""; item: string }
  snapshot: string
  anchor: "master" | "different" | "unreferenced"
  currency: string
}
export type Scope = Shared & { jobs: Job[] }
export type Picked = { charge: number; amount?: string; tax?: string }
export type Selection = {
  basis: Basis
  consol: string
  snapshot: string
  divisor?: string
  increment?: string
  picks: Picked[]
}
export type Part = {
  shipment: number
  job: string
  customer: string
  house: string
  item: string
  charge: number
  version: number
  number: string
  estimate: string
  amount: string
  tax: string
  net: string
  variance: string
  measures: Measures
  factor: string
  suggested: boolean
}
export type Result = Shared & {
  basis: Basis
  parts: Part[]
  omitted: { id: number; number: string; house: string; reason: State }[]
  proof: string
  increment?: string
  divisor?: number
  estimate: string
  variance: string
  net: string
}
export type Allocation = { result: Result; selection: Selection; reason: string }
export type RowShare = { accepted: false; allocation: Result; reason: string }
export function measurements(t: T, m: Measures) {
  return [
    m.pieces ? m.pieces + " " + t("件", "pcs") : "",
    m.weight ? m.weight + " kg" : "",
    m.volume ? m.volume + " m³" : "",
  ]
    .filter(Boolean)
    .join(" · ")
}
