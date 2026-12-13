// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { Search } from "lucide-react"
import { useLang, useQuery, queryString } from "../api"
import { money, timestamp, type T } from "../labels"
import { Heading, Empty, Load, Pager } from "../ui"
import type { Page } from "../types"
import { useLedgerQuery } from "../billing/filter"
import { LedgerNav } from "../ledgerNav"
import {
  accountNames,
  dates,
  kind,
  state,
  events,
  type JournalRow,
  type Book,
  type Application,
} from "./data"

export function History() {
  const { t } = useLang()
  const { q, query, params, filter, page } = useLedgerQuery()
  const read = useQuery<Page<Application>>(
    "periods?" +
      queryString({ q: query, page, state: params.get("state"), operation: params.get("operation") }),
  )
  return (
    <>
      <Heading
        back="/periods"
        title={t("账期复核记录", "Period review history")}
        subtitle={t(
          "可逐版复查申请时的余额和凭证，包括已重开的账期。",
          "Each request retains its original balances and vouchers, including reopened periods.",
        )}
      />
      <LedgerNav />
      <section className="card">
        <div className="card-header actions">
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              aria-label={t("查找申请", "Find request")}
              placeholder={t("申请编号", "Request ID")}
              value={q}
              onChange={(e) => filter("q", e.target.value)}
            />
          </label>
          <select
            value={params.get("operation") || ""}
            onChange={(e) => filter("operation", e.target.value)}
            aria-label={t("申请类型", "Request type")}
          >
            <option value="">{t("所有申请", "All requests")}</option>
            <option value="close">{t("锁账", "Close")}</option>
            <option value="reopen">{t("重开", "Reopen")}</option>
          </select>
          <select
            value={params.get("state") || ""}
            onChange={(e) => filter("state", e.target.value)}
            aria-label={t("复核状态", "Review status")}
          >
            <option value="">{t("全部状态", "Any status")}</option>
            <option value="pending">{t("待复核", "Pending review")}</option>
            <option value="approved">{t("已批准", "Approved")}</option>
            <option value="rejected">{t("已退回", "Rejected")}</option>
            <option value="withdrawn">{t("已撤回", "Withdrawn")}</option>
          </select>
        </div>
        {!read.data ? (
          <Load {...read} />
        ) : !read.data.count ? (
          <Empty>{t("没有匹配的申请", "No matching requests")}</Empty>
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {[
                      t("申请", "Request"),
                      t("期间", "Period"),
                      t("状态", "Status"),
                      t("凭证数", "Vouchers"),
                      t("申请人", "Requested by"),
                      t("处理人", "Resolved by"),
                    ].map((k) => (
                      <th key={k}>{k}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {read.data.results.map((r) => (
                    <tr key={r.id}>
                      <td>
                        <Link className="link" to={"/periods/" + r.id}>
                          {r.number}
                        </Link>
                        <small>{kind(r, t)}</small>
                      </td>
                      <td>{dates(r, t)}</td>
                      <td>{state(r, t)}</td>
                      <td>{r.count}</td>
                      <td>
                        {r.applicant}
                        <small>{timestamp(r.created_at)}</small>
                      </td>
                      <td>
                        {r.reviewer || "—"}
                        {r.reviewed_at && <small>{timestamp(r.reviewed_at)}</small>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={page} total={read.data.count} onPage={(p) => filter("page", p)} />
          </>
        )}
      </section>
    </>
  )
}

const zero = (n: string) => /^-?0([.]0+)?$/.test(n)

function balance(n: string, code: string, t: T) {
  if (zero(n)) return <span className="jr-zero">—</span>
  return (
    <>
      <span className="jr-dir">{n.startsWith("-") ? t("贷", "Cr") : t("借", "Dr")}</span>
      {money(n.replace(/^-/, ""), code)}
    </>
  )
}

export function Trial({
  books,
  choose,
}: {
  books: Book[]
  choose: (code: string, key: string) => void
}) {
  const { t } = useLang()
  const account = accountNames(t)
  const [selection, set] = useState("")
  const row = books.find((b) => b.currency === selection) || books[0]
  if (!row) return null
  const code = row.currency
  return (
    <section className="card jr-balance">
      <div className="card-header">
        <div>
          <h2>
            {t("科目余额", "Account balances")} · {code}
          </h2>
          <small>{t("点击科目查本期凭证", "Select an account to inspect its vouchers")}</small>
        </div>
        {books.length > 1 && (
          <select
            value={code}
            aria-label={t("余额币种", "Balance currency")}
            onChange={(e) => set(e.target.value)}
          >
            {books.map((b) => (
              <option key={b.currency} value={b.currency}>
                {b.currency} · {b.count} {t("张凭证", "vouchers")}
              </option>
            ))}
          </select>
        )}
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{t("业务科目", "Account")}</th>
              {[
                t("期初余额", "Opening"),
                t("本期借方", "Debits"),
                t("本期贷方", "Credits"),
                t("期末余额", "Closing"),
              ].map((h) => (
                <th key={h} className="numeric">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {row.accounts.map((r) => (
              <tr key={r.account}>
                <td>
                  <button className="link" type="button" onClick={() => choose(code, r.account)}>
                    {account[r.account]}
                  </button>
                </td>
                <td data-caption={t("期初余额", "Opening")} className="numeric">
                  {balance(r.opening, code, t)}
                </td>
                <td data-caption={t("本期借方", "Debits")} className="numeric">
                  {zero(r.debit) ? "—" : money(r.debit, code)}
                </td>
                <td data-caption={t("本期贷方", "Credits")} className="numeric">
                  {zero(r.credit) ? "—" : money(r.credit, code)}
                </td>
                <td data-caption={t("期末余额", "Closing")} className="numeric">
                  <strong>{balance(r.closing, code, t)}</strong>
                </td>
              </tr>
            ))}
            <tr className="aggregate">
              <td>
                {t("本期合计", "Period totals")} · {code}
              </td>
              <td />
              <td data-caption={t("本期借方", "Debits")} className="numeric">
                {money(row.debit, code)}
              </td>
              <td data-caption={t("本期贷方", "Credits")} className="numeric">
                {money(row.credit, code)}
              </td>
              <td className="numeric">{t("借贷平衡", "Balanced")}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  )
}

export function Vouchers({ rows }: { rows: JournalRow[] }) {
  const { t } = useLang(),
    accounts = accountNames(t),
    labels = events(t)
  return (
    <div className="jr-list">
      {rows.map((r) => (
        <article className="jr-line" key={r.id}>
          <div className="jr-voucher">
            <strong>
              {labels[r.event]} · {r.direction}
            </strong>
            <div>
              {r.day}
              {r.inferred && <em>{t("推定", "Inferred")}</em>}
            </div>
            <small>{r.id}</small>
          </div>
          <div className="jr-doc">
            <strong>{r.party}</strong>
            <div>
              {r.item}
              {r.item && " · "}
              {r.reference}
            </div>
            <div className="actions">
              {r.shipment && (
                <Link className="link" to={"/shipments/" + r.shipment + "?tab=charges"}>
                  {r.job}
                </Link>
              )}
              {r.charge && (
                <Link className="link" to={"/charges/" + r.charge}>
                  {r.accrual ? t("原费用", "Charge") : r.number}
                </Link>
              )}
              {r.bill && (
                <Link className="link" to={"/bills/" + r.bill}>
                  {r.correction || t("账单", "Bill")}
                </Link>
              )}
              {r.remittance && (
                <Link className="link" to={"/remittances/" + r.remittance}>
                  {r.transfer}
                </Link>
              )}
              {r.funds && (
                <Link className="link" to={"/funds/" + r.funds}>
                  {r.charge ? t("资金申请", "Funding request") : r.number}
                </Link>
              )}
              {r.accrual && (
                <Link className="link" to={"/accruals?state=all&q=" + encodeURIComponent(r.number)}>
                  {r.number}
                </Link>
              )}
            </div>
          </div>
          <div className="jr-entries">
            {r.lines.map((l) => (
              <div key={l.account}>
                <span className="jr-dir">{zero(l.debit) ? t("贷", "Cr") : t("借", "Dr")}</span>
                <span>{accounts[l.account]}</span>
                <strong>
                  {r.currency} {money(zero(l.debit) ? l.credit : l.debit, r.currency)}
                </strong>
              </div>
            ))}
          </div>
        </article>
      ))}
    </div>
  )
}
