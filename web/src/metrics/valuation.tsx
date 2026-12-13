// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { ArrowLeftRight, ChevronDown } from "lucide-react"
import { useLang } from "../api"
import { type Result, type Change, type RateTable } from "./data"

function ValuationDay({ data, change }: { data: Result; change: Change }) {
  const { t } = useLang()
  const [when, set] = useState(data.scope.valuation_on)
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (when !== data.scope.valuation_on) change({ valuation_on: when, sheet: "" }, true)
      }}
    >
      <label>
        {t("估值日", "Valuation date")}
        <input
          type="date"
          required
          min="0002-01-01"
          max="9998-12-31"
          value={when}
          onChange={(e) => set(e.target.value)}
        />
      </label>
      {when !== data.scope.valuation_on && (
        <button className="btn" type="submit">
          {t("重选汇率", "Reload rates")}
        </button>
      )}
    </form>
  )
}

export function Valuation({ data: r, change }: { data: Result; change: Change }) {
  const { t } = useLang()
  const fx = r.finance
  if (!fx) return null
  const { basis, units, choices, may_convert } = fx
  const currency = r.scope.currency
  const purpose = (sheet: RateTable) =>
    sheet.kind === "planning" ? t("计划", "Planning") : t("记账", "Accounting")
  const select = (id: string) => {
    const sheet = choices.find((x) => String(x.id) === id)
    const code = sheet && !sheet.units.includes(currency) ? sheet.base : currency
    change({ sheet: id, currency: code, valuation_on: r.scope.valuation_on }, true)
  }
  return (
    <div className="mt-valuation">
      <div className="mt-flex">
        <label>
          <ArrowLeftRight size={15} />
          {basis ? t("折算至", "Convert to") : t("仅看原币", "Single currency")}
          <select
            aria-label={t("报表币种", "Report currency")}
            value={currency}
            onChange={(e) => change({ currency: e.target.value }, true)}
          >
            {(basis ? basis.units : units).map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        {may_convert && (
          <>
            <ValuationDay key={r.scope.valuation_on} data={r} change={change} />
            <select
              aria-label={t("适用汇率表", "Rate sheet")}
              value={r.scope.sheet}
              onChange={(e) => select(e.target.value)}
            >
              <option value="">{t("不折算", "No conversion")}</option>
              {choices.map((s) => (
                <option key={s.id} value={s.id}>
                  {purpose(s)} · {s.series} / {s.edition} · {s.number}
                </option>
              ))}
            </select>
            {!choices.length && (
              <Link to="/work/exchange-rates" className="link">
                {t("当日无适用表，查看汇率", "No eligible rates. View sheets")} ↗
              </Link>
            )}
          </>
        )}
        {!basis && units.length > 1 && <small>{t("其他币种未计入", "Other currencies excluded")}</small>}
      </div>
      {basis && (
        <details>
          <summary>
            <ChevronDown size={14} />
            {t("本期与上期均采用 ", "Both periods use ")}
            {r.scope.valuation_on} · {basis.number} · {purpose(basis)}
            {t("汇率", " rates")}
          </summary>
          <div>
            <Link className="link" to={"/work/exchange-rates/" + basis.id}>
              {basis.series} / {basis.edition} · {basis.start} – {basis.end} ↗
            </Link>
            <p>
              {basis.source} · {basis.checksum.slice(0, 16)}
            </p>
            <small>
              {t("每 1 ", "Per 1 ")}
              {basis.base}
              {t(" 对应的外币单位，逐行折算。", " in foreign units, rounded per line.")}
            </small>
            <dl>
              {Object.entries(basis.rates).map(([name, value]) => (
                <div key={name}>
                  <dt>{name}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          </div>
        </details>
      )}
    </div>
  )
}
