// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "../labels"

export type Permission =
  "track" | "packing" | "documents" | "quotes" | "booking" | "service" | "extras" | "billing" | "remit"
export type Audience = "selected" | "account"
export type CustomerGrant = {
  id: number
  version: number
  office: string
  zone: string
  country: string
  customer: string
  contact: string
  state: "active" | "pending"
  scope: Audience
  permissions: Permission[]
  until: string
  training: boolean
}
export const permissions: Permission[] = [
  "track",
  "documents",
  "packing",
  "quotes",
  "booking",
  "service",
  "extras",
  "billing",
  "remit",
]
export const limited: Permission[] = ["track", "documents", "packing", "service", "extras"]
export const labels: Record<Permission, [string, string]> = {
  track: ["货物追踪", "Track freight"],
  documents: ["单证交接", "Documents"],
  quotes: ["询价与报价", "Quotes & pricing"],
  booking: ["提交订舱", "Booking requests"],
  packing: ["装箱与标签", "Packing & labels"],
  service: ["服务申请", "Service requests"],
  extras: ["追加服务确认", "Extra service approvals"],
  remit: ["付款通知", "Payment notices"],
  billing: ["账单核对", "Billing"],
}
export const explain: Record<Permission, [string, string]> = {
  track: ["查看运输安排、进度和异常", "Schedules, milestones and exceptions"],
  documents: ["下载已授权文件，提交资料", "Receive and submit authorized documents"],
  quotes: ["查看报价与专属价格，发起询价", "Request, view and respond to prices"],
  booking: ["提交和修订订舱委托", "Submit and update shipping instructions"],
  packing: ["按单票提交装箱单、打印包件标签", "Submit packing lists and print package labels"],
  service: ["咨询、变更、投诉和验收", "Questions, changes, complaints and receipts"],
  extras: ["按单票追加服务并决定是否接受费用", "Order services and approve related charges"],
  remit: ["提交付款凭据，跟踪到账核实情况", "Submit remittance evidence and track review"],
  billing: ["查看应付给货代的账单并反馈差异", "Review customer invoices and raise discrepancies"],
}
export function range(t: T, scope: Audience) {
  return scope === "selected"
    ? t("指定单票", "Selected shipments")
    : t("整户业务", "All business for this customer")
}
export function names(t: T, rights: Permission[]) {
  return permissions
    .filter((k) => rights.includes(k))
    .map((k) => t(...labels[k]))
    .join(" · ")
}
