// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "./labels"
import type { Shipment } from "./types"
import { Ship, Plane, Truck, TrainFront, Route, Package, Waves } from "lucide-react"

export type Vocabulary = Record<string, [string, string]>
export const modes: Vocabulary = {
  ocean: ["海运", "Ocean"],
  air: ["空运", "Air"],
  road: ["公路", "Road"],
  rail: ["铁路", "Rail"],
  river: ["内河", "Inland waterway"],
  multimodal: ["多式联运", "Multimodal"],
  parcel: ["快递", "Parcel"],
}
export const icons: Record<string, typeof Ship> = {
  ocean: Ship,
  air: Plane,
  road: Truck,
  rail: TrainFront,
  river: Waves,
  multimodal: Route,
  parcel: Package,
}
export const directions: Vocabulary = {
  export: ["出口", "Export"],
  import: ["进口", "Import"],
  domestic: ["境内", "Domestic"],
  transit: ["过境", "Transit"],
  cross_trade: ["第三国", "Cross-trade"],
}
export const categories: Vocabulary = {
  general: ["普货", "General"],
  cold: ["温控", "Temperature controlled"],
  fresh: ["鲜活易腐", "Perishable"],
  medical: ["医药", "Healthcare"],
  hazardous: ["危险品", "Dangerous goods"],
  valuable: ["贵重", "Valuable"],
  fragile: ["易碎", "Fragile"],
  liquid: ["液体", "Liquid"],
  bulk: ["散货", "Bulk"],
  project: ["工程大件", "Project cargo"],
  vehicle: ["车辆", "Vehicles"],
  live: ["活体", "Live animals"],
  food: ["食品", "Food"],
  electronics: ["电子产品", "Electronics"],
  fashion: ["服饰", "Apparel"],
  bonded: ["保税", "Bonded"],
  mail: ["邮件", "Mail"],
  household: ["个人物品", "Personal effects"],
  special: ["其他特殊货物", "Other special cargo"],
}
export const bases: Vocabulary = {
  unit: ["按运输单元", "Per unit"],
  job: ["按票", "Per job"],
  kg: ["毛重 kg", "Gross kg"],
  cbm: ["体积 m³", "Volume m³"],
  chargeable: ["计费重量 kg", "Chargeable kg"],
  wm: ["计费吨 W/M", "Revenue ton W/M"],
}
const boxes = "20GP 40GP 40HQ 45HQ 20RF 40RF 20OT 40OT 20FR 40FR 20TK 40TK"
const water = boxes + " LCL BULK BREAK RORO CHARTER"
const equipment: Record<string, string> = {
  ocean: water,
  river: water,
  road: "FTL LTL PALLET PIECE BULK TANK " + boxes,
  rail: boxes + " WAGON TRAIN LCL BULK PALLET TANK",
  air: "LOOSE ULD PALLET PIECE CHARTER",
  parcel: "PIECE BAG PALLET",
}
export const unitNames: Vocabulary = {
  LCL: ["拼箱", "Less than container"],
  BULK: ["散货", "Bulk"],
  BREAK: ["件杂货", "Breakbulk"],
  RORO: ["滚装", "Roll-on / roll-off"],
  CHARTER: ["包机或包船", "Charter"],
  LOOSE: ["散件", "Loose freight"],
  ULD: ["集装器", "Unit load device"],
  PALLET: ["托盘", "Pallet"],
  PIECE: ["件", "Piece"],
  FTL: ["整车", "Full truckload"],
  LTL: ["零担", "Less than truckload"],
  TANK: ["罐车", "Tank"],
  WAGON: ["车皮", "Wagon"],
  TRAIN: ["整列", "Block train"],
  BAG: ["袋包", "Bag"],
}
export const equipmentList = (mode?: string) => [
  ...new Set((equipment[mode || ""] || Object.values(equipment).join(" ")).split(" ")),
]
export const nameOf = (t: T, words: Vocabulary, key: string) => (words[key] ? t(...words[key]) : key)
export const unitOptions = (t: T, mode?: string) =>
  equipmentList(mode).map(
    (code) => [code, unitNames[code] ? code + " · " + t(...unitNames[code]) : code] as [string, string],
  )
export const modeLabel = (t: T, r: { mode: string; direction: string }) =>
  nameOf(t, modes, r.mode) + " · " + nameOf(t, directions, r.direction)
export const waterMode = (mode: string) => ["ocean", "river"].includes(mode)
export const fieldLabel = (t: T, mode: string, key: string) => {
  if (key === "direction") return t("业务方向", "Direction")
  if (key === "mode") return t("运输方式", "Mode")
  if (!mode || waterMode(mode)) return undefined
  const air = mode === "air"
  const words: Vocabulary = {
    vessel: air ? ["航司 / 机型", "Airline / Aircraft"] : ["运输工具", "Vehicle / Equipment"],
    voyage: air ? ["航班号", "Flight"] : ["班次 / 车次", "Service"],
    hbl: air ? ["航空分运单 HAWB", "HAWB"] : ["分运单号", "House waybill"],
    mbl: air ? ["航空主运单 MAWB", "MAWB"] : ["主运单号", "Master waybill"],
    cutoff: ["截货日期", "Cargo cut-off"],
    etd: ["预计启运", "ETD"],
    eta: ["预计到达", "ETA"],
    booking: ["预报或订舱号", "Pre-alert / Booking"],
    consol: ["主运单 / 集运", "Master file"],
  }
  return words[key] ? t(...words[key]) : undefined
}
export const describe = (t: T, key: string, value: string) => {
  const vocab: Record<string, Vocabulary> = {
    mode: modes,
    direction: directions,
    category: categories,
    basis: bases,
  }
  return vocab[key] ? nameOf(t, vocab[key], value) : value
}
export function stageName(
  t: T,
  stage: string,
  profile: Partial<Pick<Shipment, "mode" | "direction" | "requires_boxes" | "equipment">>,
) {
  if (profile.direction && stage === "draft")
    return profile.direction === "import"
      ? t("待预报", "Awaiting pre-alert")
      : t("待订舱", "Awaiting booking")
  if (profile.direction && stage === "booked")
    return profile.direction === "import" ? t("已预报", "Pre-alerted") : t("已订舱", "Booked")
  if (stage === "loaded") {
    const packed = profile.requires_boxes ?? boxes.split(" ").includes(profile.equipment ?? "")
    return packed ? t("已装箱", "Loaded") : t("已装载", "Loaded")
  }
  if (profile.mode && stage === "arrived")
    return waterMode(profile.mode) ? t("已到港", "Arrived") : t("已到达", "Arrived")
  return undefined
}
