// SPDX-FileCopyrightText: 2026 yangbobo2021
import { NavLink } from "react-router-dom"
import { useApp, useLang } from "./api"
import { finance } from "./labels"
import "./ledger.css"

export function LedgerNav() {
  const { t } = useLang(),
    { workspace } = useApp()
  return (
    <nav className="job-tabs ledger-tabs noprint">
      <NavLink to="/charges" end>
        {t("费用明细", "Charges")}
      </NavLink>
      <NavLink to="/bills">{t("账单管理", "Freight bills")}</NavLink>
      {(finance.includes(workspace.role) || workspace.role === "auditor") && (
        <NavLink to="/payables">{t("供应商对账", "Supplier matching")}</NavLink>
      )}
      <NavLink to="/accruals">{t("成本预提", "Accruals")}</NavLink>
      {(finance.includes(workspace.role) || workspace.role === "auditor") && (
        <NavLink to="/funds">{t("资金申请", "Funding")}</NavLink>
      )}
      <NavLink to="/aging">{t("账龄与对账", "Open accounts")}</NavLink>
      <NavLink to="/statements">{t("期间对账", "Statements")}</NavLink>
      {(finance.includes(workspace.role) || workspace.role === "auditor") && (
        <NavLink to="/periods">{t("业务账与锁账", "Freight register")}</NavLink>
      )}
      <NavLink to="/credit">{t("客户授信", "Credit")}</NavLink>
      {(finance.includes(workspace.role) || workspace.role === "auditor") && (
        <>
          <NavLink to="/receipts">{t("到账核实", "Receipt matching")}</NavLink>
          <NavLink to="/collections">{t("回款跟进", "Collections")}</NavLink>
          <NavLink to="/cashflow">{t("收付预测", "Cash outlook")}</NavLink>
        </>
      )}
      <NavLink to="/remittances">{t("收付流水", "Remittances")}</NavLink>
      {(finance.includes(workspace.role) || workspace.role === "auditor") && (
        <NavLink to="/opening-balances">{t("期初往来", "Opening balances")}</NavLink>
      )}
    </nav>
  )
}
