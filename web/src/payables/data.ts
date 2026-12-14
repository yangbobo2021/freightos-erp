// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { RowShare } from "./shares"
import type { Row } from "../types"
import type { T } from "../labels"

export type SourceLine = {
  original?: string
  ref: string
  item: string
  amount: string
  tax: string
  source?: number | null
}
export type Fields = {
  vendor: string
  reference: string
  issue_on: string
  due_on: string
  currency: string
  total: string
  tax_total: string
  lines: SourceLine[]
}
export type FileInfo = Row & {
  kind: "invoice" | "credit"
  filename: string
  checksum: string
  mime: string
  method: string
  actor: string
  vendor: string
  reference: string
  archived_reason: string
  currency: string
  total: string
  count: number
  warnings: string[]
  linked: boolean
}
export type Assigned = {
  charge: number
  version: number
  number: string
  reason: string
  item: string
  accepted: boolean
  estimate: string
}
export type Source = FileInfo & {
  message: { part: number; filename: string; checksum: string } | null
  text: string
  extracted: Fields & { calculated?: string; scan?: import("../scan/data").ScanMap }
  corrections: Correction[]
  inspections: {
    id: number
    number: string
    revision: number
    current: boolean
    edition: number
    held: boolean
    state: string
  }[]
  results: {
    number: string
    bill: number
    state: string
    checked: Fields
    items: (Assigned | RowShare)[]
    method: string
    evidence: string
    actor: string
    accepted: number
    amended: string[]
    created_at: string
  }[]
}
export type Correction = {
  id: number
  checked: Fields
  actor: string
  reviewer: string
  reason: string
  state: "pending" | "approved" | "rejected" | "withdrawn"
  created_at: string
  evidence: string
  amended: string[]
  items: (Assigned & { bill: number; invoice: string; paid: string; available: string; job: string })[]
  parts: {
    bill: number
    number: string
    kind: string
    changes: {
      charge: number
      number: string
      item: string
      before: string
      amount: string
      tax: string
      paid: string
      after: string
      job: string
    }[]
  }[]
}
export type CreditFee = Fee & {
  available: string
  paid: string
  included_tax: string
  bill: number
  invoice: string
}
export type Fee = {
  id: number
  version: number
  number: string
  job: string
  item: string
  estimate: string
  party: string
  currency: string
}
export type Candidate = Fee & {
  master: string
  house: string
  factors: string[]
  variance: string | null
  history: number
}
export type Ranking = {
  share?: { consol: string; master: string; jobs: number }
  bill?: number
  reason: string
  proposed: number | null
  options: Candidate[]
}
export type Proposal = {
  originals?: { id: number; number: string; reference: string; issue_on: string; charges: CreditFee[] }[]
  document: Fields
  rows: Ranking[]
  snapshot: string
  limited: boolean
  amended: string[]
}

export function names(t: T): Record<string, string> {
  return {
    original: t("原账单号", "Original bill no."),
    vendor: t("供应商", "Supplier"),
    reference: t("账单号", "Bill number"),
    issue_on: t("账单日期", "Bill date"),
    due_on: t("到期日", "Due date"),
    currency: t("币种", "Currency"),
    total: t("价税合计", "Gross total"),
    tax_total: t("内含税合计", "Total tax"),
    item: t("收费项目", "Description"),
    amount: t("含税金额", "Gross"),
    tax: t("内含税", "Tax"),
    ref: t("单票或运输引用", "Job or document"),
    rows: t("行数", "Line count"),
    lines: t("明细", "Line items"),
  }
}
export function factors(t: T): Record<string, string> {
  return {
    original: t("原账单号", "Original bill"),
    charge: t("费用号", "Charge no."),
    job: t("单票号", "Shipment"),
    house: t("分单号", "House"),
    master: t("主单号", "Master"),
    consol: t("集运编号", "Consolidation"),
    order: t("委托编号", "Reference"),
    booking: t("订舱号", "Booking"),
    party: t("供应商", "Supplier"),
    item: t("费用名称", "Description"),
    amount: t("金额", "Amount"),
    history: t("已复核历史", "Reviewed history"),
  }
}
export function why(t: T): Record<string, string> {
  return {
    insufficient: t("证据不足", "Insufficient evidence"),
    no_match: t("没有匹配项", "No candidates"),
    limited: t("待缩小范围", "Narrow the pool"),
    ambiguous: t("多票相似", "Ambiguous"),
    collision: t("多行指向同项", "Competing matches"),
    variance: t("价格有差异", "Cost variance"),
    matched: t("建议匹配", "Suggested"),
    master: t("主单涉及多票", "Master spans shipments"),
  }
}
export function mode(t: T, kind: string) {
  return kind === "vision"
    ? t("本机 OCR", "Local OCR")
    : kind === "model"
      ? t("模型识别", "Model")
      : t("本地解析", "Local parser")
}
export function warnings(t: T, list: string[]) {
  const texts: Record<string, string> = {
    mixed: t("原件有正负混列，请按收费与冲减拆分后核对", "Split charges and credits before matching"),
    credit_sign: t(
      "负数或括号表示冲减，以下按冲减金额的绝对值核对",
      "Negative values indicate credits. Verify the positive credit magnitudes below.",
    ),
    money: t("核对原币和金额格式", "Check money and currency"),
    total: t("合计不符", "Total mismatch"),
    tax: t("内含税不符", "Tax mismatch"),
    lines: t("未提取到明细", "No lines found"),
    columns: t("请核对表头", "Review columns"),
    limit: t(
      "超出 100 行，请拆成明确的子账单后核对",
      "Over 100 lines. Reconcile separately itemized bills.",
    ),
    scan: t("需要图像识别或人工补录", "OCR or manual entry needed"),
    truncated: t("仅提取部分内容，请核对全部原件", "Partial extraction. Check the complete original."),
    incomplete: t("有费用行缺少金额", "Some amounts missing"),
  }
  return [
    ...new Set(
      list.map((v) => {
        const [tag, field] = v.split(":")
        return (
          texts[tag] ||
          (tag === "conflict" ? t("多值冲突", "Conflicting") : t("需核对", "Check")) +
            " · " +
            (names(t)[field] || field || v)
        )
      }),
    ),
  ].join(" / ")
}
