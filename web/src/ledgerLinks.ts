// SPDX-FileCopyrightText: 2026 yangbobo2021
import { commercial, finance } from "./labels"
import type { Role } from "./types"
import type { Phrase } from "./work/types"

const tabs: [string, Phrase, "finance"?][] = [
  ["charges", ["费用明细", "Charges"]],
  ["bills", ["账单管理", "Freight bills"]],
  ["payables", ["供应商对账", "Supplier matching"], "finance"],
  ["accruals", ["成本预提", "Accruals"]],
  ["funds", ["资金申请", "Funding"], "finance"],
  ["aging", ["账龄与对账", "Open accounts"]],
  ["statements", ["期间对账", "Statements"]],
  ["periods", ["业务账与锁账", "Freight register"], "finance"],
  ["credit", ["客户授信", "Credit"]],
  ["receipts", ["到账核实", "Receipt matching"], "finance"],
  ["collections", ["回款跟进", "Collections"], "finance"],
  ["cashflow", ["收付预测", "Cash outlook"], "finance"],
  ["remittances", ["收付流水", "Remittances"]],
  ["opening-balances", ["期初往来", "Opening balances"], "finance"],
]

export function ledgerLinks(role: Role) {
  if (!commercial.includes(role)) return []
  return tabs
    .filter(([, , access]) => !access || finance.includes(role) || role === "auditor")
    .map(([key, name]) => ({ path: "/" + key, name }))
}

export const ledgerSections = new Set(tabs.map(([key]) => key).filter((key) => key !== "bills"))
