// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Plus, Trash2 } from "lucide-react"
import { useLang } from "./api"
import { money, type T } from "./labels"
import type { Draft, Quote, Surcharge, QuoteTotals } from "./types"
import "./prices.css"

// Preview amounts in minor units. Stored approvals and invoices use server-side Decimal values.
export function cents(value: string) {
  const match = /^(\d+)(?:\.(\d{0,2}))?$/.exec(value)
  return match ? BigInt(match[1]) * 100n + BigInt((match[2] || "").padEnd(2, "0")) : 0n
}
export function amount(n: bigint) {
  const a = n < 0n ? -n : n
  return (n < 0n ? "-" : "") + String(a / 100n) + "." + String(a % 100n).padStart(2, "0")
}

function preview(draft: Draft, extras: Surcharge[]): QuoteTotals {
  const data: Record<string, { buy: bigint; sell: bigint }> = {}
  const units = Number(draft.quantity) || 0
  if (!Number.isSafeInteger(units) || units < 1 || units > 999) return {}
  for (const line of [
    {
      currency: String(draft.currency),
      buy: String(draft.buy),
      sell: String(draft.sell),
      basis: "unit",
    },
    ...extras,
  ]) {
    const row = (data[line.currency] ??= { buy: 0n, sell: 0n })
    const qty = line.basis === "unit" ? BigInt(units) : 1n
    row.sell += cents(line.sell) * qty
    row.buy += cents(line.buy) * qty
  }
  return Object.fromEntries(
    Object.entries(data).map(([k, r]) => [
      k,
      { sell: amount(r.sell), buy: amount(r.buy), margin: amount(r.sell - r.buy) },
    ]),
  )
}

export function totalText(totals: QuoteTotals, key: "buy" | "sell" | "margin", client = false) {
  return Object.entries(totals)
    .filter(([, v]) => !client || Number(v.sell) > 0)
    .map(([code, v]) => code + " " + money(v[key]))
    .join("  /  ")
}

export function QuoteFigures({ totals }: { totals: QuoteTotals }) {
  const { t } = useLang()
  return (
    <div className="price-totals">
      {Object.entries(totals).map(([code, row]) => (
        <div className="figures" key={code}>
          <div>
            <small>{t("销售总额", "Sell total")}</small>
            <strong>
              {code} {money(row.sell)}
            </strong>
          </div>
          <div>
            <small>{t("预计成本", "Cost")}</small>
            <strong>
              {code} {money(row.buy)}
            </strong>
          </div>
          <div>
            <small>{t("预计毛利", "Margin")}</small>
            <strong className={Number(row.margin) < 0 ? "negative" : "accent"}>
              {code} {money(row.margin)}
            </strong>
          </div>
        </div>
      ))}
    </div>
  )
}

export function clientLines(row: Quote, t: T) {
  const lines = [
    { item: t("海运费", "Ocean freight"), sell: row.sell, basis: "unit", currency: row.currency },
    ...row.surcharges.filter((s) => Number(s.sell) > 0),
  ]
  return lines.map((s) => {
    const units = s.basis === "unit" ? row.quantity : 1
    return {
      title: s.item,
      basis: s.basis === "unit" ? t("按柜", "Per unit") : t("按票", "Per job"),
      quantity: units,
      price: s.currency + " " + money(s.sell),
      total: s.currency + " " + money(amount(cents(s.sell) * BigInt(units))),
    }
  })
}
export function QuoteLines({ row, client = false }: { row: Quote; client?: boolean }) {
  const { t } = useLang()
  if (client)
    return (
      <div className="bill-print">
        <table>
          <thead>
            <tr>
              <th>{t("项目", "Item")}</th>
              <th>{t("计量", "Basis")}</th>
              <th>{t("数量", "Qty")}</th>
              <th>{t("单价", "Price")}</th>
              <th>{t("小计", "Subtotal")}</th>
            </tr>
          </thead>
          <tbody>
            {clientLines(row, t).map((r, i) => (
              <tr key={i}>
                <td>{r.title}</td>
                <td>{r.basis}</td>
                <td>{r.quantity}</td>
                <td>{r.price}</td>
                <td>{r.total}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  return (
    <div className="fees-inside">
      {row.surcharges.map((line, i) => (
        <div className="fee-line" key={i}>
          <div>
            <b>{line.item}</b>
            <small>
              {line.party || "—"} ·{" "}
              {line.basis === "unit"
                ? t("按柜", "Per container") + " × " + row.quantity
                : t("按票", "Per job")}
            </small>
          </div>
          <div>
            <b>
              {line.currency} {money(line.sell)}
            </b>
            <small>
              {t("单位成本", "Unit cost")} {money(line.buy)}
            </small>
          </div>
        </div>
      ))}
    </div>
  )
}

interface Props {
  draft: Draft
  items: Surcharge[]
  currencies: string[]
  set: (items: Surcharge[]) => void
}
export function ExtraEditor({ draft, items, currencies, set }: Props) {
  const { t } = useLang()
  const add = () =>
    set([
      ...items,
      {
        item: "",
        party: "",
        currency: String(draft.currency || "USD"),
        basis: "job",
        buy: "",
        sell: "",
      },
    ])
  const update = (index: number, field: keyof Surcharge, value: string) =>
    set(items.map((l, i) => (i === index ? { ...l, [field]: value } : l)))
  return (
    <>
      <div className="extras">
        <div className="section-header">
          <h3>
            {t("附加费用", "Surcharges")} · {items.length}
          </h3>
          <button type="button" className="btn tiny" onClick={add} disabled={items.length >= 30}>
            <Plus size={14} />
            {t("加一项费用", "Add fee")}
          </button>
        </div>
        {!!items.length && (
          <small>
            {t(
              "有成本时填写应付单位。卖价为 0 的费用不进入客户报价。",
              "Enter the supplier for costs. Items with zero sell price stay internal.",
            )}
          </small>
        )}
        {items.map((line, i) => (
          <div key={i} className="fee-fields">
            <div className="section-header">
              <h3>
                {t("附加费", "Charge")} {i + 1}
              </h3>
              <button
                type="button"
                className="icon"
                aria-label={t("移除此项", "Remove line")}
                onClick={() => set(items.filter((_, n) => n !== i))}
              >
                <Trash2 size={14} />
              </button>
            </div>
            <div className="form-grid">
              <label>
                {t("费用项目", "Item")}
                <input
                  name={"fee-" + i + "-item"}
                  required
                  maxLength={100}
                  value={line.item}
                  onChange={(e) => update(i, "item", e.target.value)}
                />
              </label>
              <label>
                {t("应付单位", "Supplier")}
                <input
                  name={"fee-" + i + "-party"}
                  required={Number(line.buy) > 0}
                  maxLength={160}
                  value={line.party}
                  onChange={(e) => update(i, "party", e.target.value)}
                />
              </label>
              <label>
                {t("计费方式", "Basis")}
                <select
                  name={"fee-" + i + "-basis"}
                  value={line.basis}
                  onChange={(e) => update(i, "basis", e.target.value)}
                >
                  <option value="job">{t("按票", "Per job")}</option>
                  <option value="unit">{t("按柜", "Per container")}</option>
                </select>
              </label>
              <label>
                {t("币种", "Currency")}
                <select
                  name={"fee-" + i + "-currency"}
                  value={line.currency}
                  onChange={(e) => update(i, "currency", e.target.value)}
                >
                  {currencies.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              </label>
              {(["buy", "sell"] as const).map((key) => (
                <label key={key}>
                  {key === "sell" ? t("单位卖价", "Unit sell") : t("单位成本", "Unit cost")}
                  <input
                    type="number"
                    required
                    name={"fee-" + i + "-" + key}
                    min={0}
                    max="9999999999.99"
                    step=".01"
                    value={line[key]}
                    onChange={(e) => update(i, key, e.target.value)}
                  />
                </label>
              ))}
            </div>
          </div>
        ))}
      </div>
      {!!draft.sell && !!draft.buy && <QuoteFigures totals={preview(draft, items)} />}
    </>
  )
}
