// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Copy, Phrase } from "../work/types"

export type Scope = { key: string; label: string; side: "AP" | "AR"; house: number | null }
export type Deal = {
  id: number
  number: string
  carrier: string
  currency: string
  freight: string
  basis: string
  quantity: string
  kg?: string
  rate?: string
  minimum?: string
  higher?: boolean
  floor?: boolean
}
export type BillLine = {
  id: number
  number: string
  reference: string
  edition: number
  state: string
  amount: string
  tax: string
  estimate: string
}
export type Fee = {
  id: number
  number: string
  job: number
  party: string
  item: string
  currency: string
  amount: string
  state: string
  invoice: string
  freight: boolean
  bill?: BillLine
}
export type Basis = {
  label: string
  side: Scope["side"]
  scope: string
  carrier: string
  cargo: { weight: string; volume: string; pieces: number }
  transport: Copy
  schedule_review: boolean
  jobs: { id: number; number: string; label: string; customer: string; quote: Deal | null }[]
  charges: Fee[]
}
export type Terms = {
  currency: string
  kg: string
  method: "weight" | "flat"
  rate: string
  minimum: string
  flat: string
  payment: string
  valuation: string
  tax: string
  tax_payment: string
  others_payment: string
  others: { item: string; payee: string; amount: string }[]
  charges: number[]
}
export type Totals = {
  freight: string
  valuation: string
  tax: string
  agent: string
  carrier: string
  total: string
}
export type Calculation = {
  freight: string
  total: string
  floor: boolean
  split: { prepaid: Totals; collect: Totals }
  flags: string[]
  notes: string[]
  unlinked: string[]
  quoted: string | null
  quoted_kg: string | null
  quoted_difference: string | null
  recorded: string | null
  recorded_difference: string | null
  draft: string | null
  draft_difference: string | null
}
export type Facts = { terms: Terms; result: Calculation; paper: Copy; digest: string }
export type Preview = Facts & { ticket: string; explain: boolean }
export type Version = {
  id: number
  edition: number
  number: string
  version: number
  actor: string
  created: string
  withdrawn: string | null
}
export type Saved = Facts &
  Version & {
    basis: Basis
    status: keyof typeof statusLabels
    changes: string[]
    evidence: string
    explanation: string
    can_withdraw: boolean
    withdrawn_by: string
    withdrawal: string
  }
export type Page = {
  file: string
  version: number
  mawb: string
  editable: boolean
  options: Scope[]
  scope: Scope
  basis: Basis | null
  signature: string
  total: number
  page: number
  latest: Version | null
  history: Version[]
  record: Saved | null
}

export const statusLabels = {
  current: ["依据相符", "Sources current"],
  changed: ["依据已变", "Sources changed"],
  withdrawn: ["已撤回", "Withdrawn"],
  replaced: ["历史版本", "Superseded"],
  cancelled: ["档案已撤销", "File cancelled"],
} satisfies Record<string, Phrase>

export const changes: Record<string, Phrase> = {
  transport: ["托运与航班", "Consignment & flights"],
  jobs: ["单票与成交报价", "Jobs & quotes"],
  charges: ["费用或账单", "Charges or bills"],
}
export const side = (s: Scope): Phrase =>
  s.key === "master"
    ? ["主单应付", "Master payable"]
    : s.key === "direct"
      ? ["直单应收", "Direct receivable"]
      : ["分单应收", "House receivable"]
export function initial(b: Basis, base: string): Terms {
  const quotes = b.jobs.flatMap((row) => (row.quote ? [row.quote.currency] : []))
  const fees = b.charges.filter((r) => r.freight).map((r) => r.currency)
  const codes = Array.from(new Set([...fees, ...quotes]))
  const currency = codes.length === 1 ? codes[0] : base
  return {
    currency,
    kg: "",
    method: "weight",
    rate: "",
    minimum: "",
    flat: "",
    payment: "",
    valuation: "",
    tax: "",
    tax_payment: "",
    others_payment: "",
    others: [],
    charges: [],
  }
}
export function payload(d: Terms) {
  return {
    ...d,
    rate: d.method === "weight" ? d.rate : "0",
    minimum: d.method === "weight" ? d.minimum || "0" : "0",
    flat: d.method === "flat" ? d.flat : "0",
    valuation: d.valuation || "0",
    tax: d.tax || "0",
  }
}
export function editValues(check: Saved, b: Basis) {
  const terms = check.terms
  const ids = new Set(b.charges.filter((x) => x.currency === terms.currency).map((x) => x.id))
  return { ...terms, charges: terms.charges.filter((i) => ids.has(i)) }
}
