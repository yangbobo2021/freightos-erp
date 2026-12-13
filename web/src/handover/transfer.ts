// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Connection, Offer } from "./scope"
import type { Vocabulary } from "../movement"
export const statuses: Vocabulary = {
  draft: ["待复核", "Draft"],
  sent: ["待接收", "Awaiting response"],
  accepted: ["已接收", "Accepted"],
  recalled: ["已撤回", "Recalled"],
  returned: ["已退回", "Returned"],
  void: ["已撤稿", "Discarded"],
}
export const reasons: Vocabulary = {
  party: ["往来单位不符", "Party mismatch"],
  cargo: ["货物或数量不符", "Cargo or quantity mismatch"],
  route: ["路线或班次不符", "Itinerary mismatch"],
  duplicate: ["重复交接", "Duplicate"],
  scope: ["授权范围不符", "Scope mismatch"],
  missing: ["缺少资料", "Missing information"],
  other: ["其他待核事项", "Other discrepancy"],
}
export type Summary = {
  id: number
  version: number
  number: string
  state: string
  revision: number
  current: boolean
  peer: Offer["peer"]
  mode: string
  reference: string
  size: number
  direction: "in" | "out"
  released: string | null
  answered: string | null
  receipt: string
  result: string
  active: boolean
}
export type House = {
  number: string
  hbl: string
  direct: boolean
  category: string
  equipment: string
  quantity: number
  goods: string
  pieces: number
  weight: string
  volume: string
  shipper?: string
  consignee?: string
  reference?: string
}
export type Amount = { pieces: number; weight: string; volume: string }
export type AirData = {
  total: Amount
  batches: {
    batch: string
    minimum: number
    flights: {
      origin: string
      destination: string
      code: string
      carrier: string
      aircraft: string
      depart: string
      arrive: string
    }[]
    loads: (Amount & { job: string })[]
  }[]
}
export type OceanData = {
  total: Amount
  shipper: string
  consignee: string
  carrier_ref: string
  service: string
  at: string
  units: { code: string; seal: string; equipment: string; contents: (Amount & { job: string })[] }[]
}
export type Master = {
  ocean?: OceanData
  air?: AirData
  mbl: string
  carrier: string
  vessel: string
  voyage: string
  etd: string
  eta: string
}
export type Paper = {
  slot: number
  job: string
  pack: string
  revision: number
  name: string
  kind: string
  size: number
  mime: string
  checksum: string
}
export type PaperReceipt = {
  slot: number
  receipt: string
  result: string
  decided: string | null
  posted: string | null
  pending: boolean
  available: boolean
  document?: number
  pack?: number
}
export type EventFact = { stage: string; source: string; day: string }
export type Progress = {
  options: (EventFact & { id: number; job: string })[]
  events: (EventFact & { notice: string; zone: string; sent: string; checked: string | null })[]
}
export type Payload = {
  documents?: Paper[]
  kind: "shipment" | "consol"
  reference: string
  lane: { mode: string; origin: string; destination: string; direction: string }
  fields: string[]
  houses: House[]
  master?: Master
  from: Offer["peer"]
  to: Offer["peer"]
}
export type Packet = Summary & {
  data: Payload
  digest: string
  previous: number | null
  next: number | null
  arrival?: Decision
  files?: PaperReceipt[]
  progress?: Progress
  connection: Connection
  author?: string
  reviewer?: string
  own?: boolean
  source?: number
  local: (number | null)[]
}
export const toItem = (x: Summary) => "/handover/" + x.direction + "/" + x.id

export type Recommendation = {
  id: number
  number: string
  customer: number
  name: string
  direction: string
  stage: string
  hbl: string
  signals: string[]
}
export type Hint = { position: number; review: boolean; choices: Recommendation[] }
export type Mapping = {
  position: number
  customer: number | null
  shipment: number | null
  shipper: string
  consignee: string
}
type LocalRef = { id: number; number: string }
export type Decision = {
  transport?: {
    mbl: string
    count: number
    total: Amount
    etd: string
    eta: string
    warnings: string[]
    existing: number
  }
  created?: LocalRef & { orders: LocalRef[] }
  method: string
  direction: string
  confirmation: boolean
  rows: {
    position: number
    source: string
    job: string
    customer: string
    customer_code: string
    action: string
    adds: string[]
    overlaps: string[]
    differences: Record<string, [string, string]>
    shipper: string
    consignee: string
  }[]
}
export type Review = Decision & { snapshot: string }
