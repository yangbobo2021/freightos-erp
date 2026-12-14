// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "../labels"

export type Kind =
  "contact" | "promise" | "wait" | "reconcile" | "assign" | "escalate" | "release" | "close"
export type Advice = {
  action: Kind | "done" | "monitor"
  days: number
  count: number
  version: string
  date: string
  reason: string
}
type Receipt = {
  bank_share?: { currency: string; amount: string }
  id: number
  remittance: number | null
  number: string
  amount: string
  paid_on: string
  reversed: boolean
}
export type PromiseRecord = {
  id: number
  number: string
  by: string
  day: string
  amount: string
  paid: string
  on_time: string
  remaining: string
  state: "kept" | "part" | "expected" | "reconcile" | "late" | "missed" | "reopened" | "released"
  receipts: Receipt[]
}
export type Account = {
  party: string
  currency: string
  count: number
  balance: string
  held: string
  overdue: string
  collectible: string
  current: string
  days: number
  owner: number | null
  owner_name: string
  follow_on: string | null
  due: boolean
  advice: Advice
  promise: PromiseRecord | null
  rank: number
}
type Item = {
  id: number
  number: string
  item: string
  invoice: string
  days: number
  due_on: string
  job: string
  shipment: number | null
  link: string
  amount: string
  held: boolean
  collectible: boolean
}
type History = {
  id: number
  number: string
  created_at: string
  actor: string
  owner: string
  next_on: string | null
  channel: string
  evidence: string
  decision: string
  kind: Kind
  advice: Advice
  snapshot: { collectible: string; items: Item[] }
  promise: PromiseRecord | null
  released: string
}
export type Case = Account & {
  digest: string
  items: Item[]
  history: History[]
  history_count: number
  draft: { zh: string; en: string } | null
}
export const actions = (t: T) => ({
  contact: t("联系客户", "Contact customer"),
  promise: t("登记付款承诺", "Record promise"),
  wait: t("等待跟进", "Wait for review"),
  reconcile: t("内部核对", "Reconcile"),
  assign: t("指定负责人", "Assign owner"),
  escalate: t("升级处理", "Escalate"),
  release: t("撤回承诺", "Withdraw promise"),
  close: t("归档", "Close case"),
  done: t("已归档", "Closed"),
  monitor: t("未到期", "Not due"),
})
export const outcomes = (t: T) => ({
  kept: t("如期兑现", "Kept"),
  part: t("部分兑现", "Part paid"),
  expected: t("待兑现", "Pending"),
  reconcile: t("需复核", "Check balance"),
  late: t("逾期兑现", "Paid late"),
  missed: t("承诺已逾期", "Missed"),
  reopened: t("回款已冲回", "Reopened"),
  released: t("已撤回", "Withdrawn"),
})
export const channels = (t: T): Record<string, string> => ({
  email: t("邮件", "Email"),
  phone: t("电话", "Phone"),
  portal: t("客户平台", "Portal"),
  meeting: t("会面", "Meeting"),
  other: t("其他", "Other"),
})
export const active = (p: PromiseRecord | null) =>
  p && ["expected", "part", "missed", "reconcile"].includes(p.state)
export function note(row: Account, t: T) {
  const p = row.promise
  const { days, count, reason } = row.advice
  if (row.advice.action === "assign")
    return t("原负责人不再办理此业务。请重新分派。", "Reassign this account to an active collector.")
  if (reason === "reconcile")
    return t(
      "未结余额与未兑现承诺不符，请核对争议、抵扣和冲回。",
      "The open amount no longer covers the promise. Check disputes, offsets and reversals.",
    )
  if (p && active(p))
    return t(
      "承诺日 " + p.by + "，尚待到账 " + row.currency + " " + p.remaining + "。",
      "Promised by " + p.by + ". Remaining " + row.currency + " " + p.remaining + ".",
    )
  if (reason === "hold")
    return t("已暂停催收。请先处理争议或更正。", "Resolve the dispute or pending adjustment first.")
  if (reason === "zero") return t("当前已无未结应收。", "No outstanding invoices.")
  if (reason === "early") return t("暂时无需联系客户。", "No reminder is due.")
  if (row.advice.action === "wait")
    return t("已安排在 " + row.follow_on + " 跟进。", "Review scheduled for " + row.follow_on + ".")
  return t(
    count + " 项可催收，最长已逾期 " + days + " 天。",
    count + " items to collect. Oldest is " + days + " days overdue.",
  )
}
