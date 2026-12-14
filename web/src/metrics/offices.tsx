// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Check, Search, SlidersHorizontal } from "lucide-react"
import { useApp, useLang } from "../api"
import { day, roles } from "../labels"
import type { Role } from "../types"
import { text, useTitles, type Report, type Total, type Attr, type Dim } from "./data"

type Unit = {
  id: number
  name: string
  code: string
  country: string
  zone: string
  currency: string
  entity: "company" | "branch"
  role: Role
}
export type Comparison = { current: Total; previous: Total }
export type Office = Unit &
  Group & { today: string; other_currencies: string[]; digest: string; to: string; prior: string }
export type Group = Comparison & { country: string; vs_total: Record<string, string | null> }
export type Menu = { offices: Unit[]; limit: number; filters: string[]; reports: Report[] }
export type OfficeReport = Comparison & {
  scope: Attr
  report: Report
  facets: Record<string, Dim[]>
  previous_from: string
  previous_through: string
  offices: Office[]
  regions: Group[]
  digest: string
  as_of: string
  context: string
}
export function fullName(unit: Unit) {
  return [unit.code, unit.name].filter(Boolean).join(" · ")
}
const optionsFor = (report: Report, source: Attr, currency: string) => {
  const picked: Attr = {
    report: report.key,
    by: Object.keys(report.dates)[0],
    metric: report.metric,
    from_on: source.from_on || day(-29),
    through: source.through || day(),
  }
  if (report.financial) picked.currency = source.currency || currency
  return picked
}

export function Conditions({
  menu,
  data,
  apply,
  close,
}: {
  menu: Menu
  data?: OfficeReport
  apply: (v: Attr) => void
  close?: () => void
}) {
  const { workspace, geography } = useApp(),
    { t } = useLang()
  const title = useTitles()
  const [term, set] = useState("")
  const [ids, pick] = useState<number[]>(() => data?.offices.map((w) => w.id) ?? [workspace.id])
  const [options, select] = useState(
    () => data?.scope ?? optionsFor(menu.reports[0], {}, workspace.base_currency),
  )
  const report = menu.reports.find((r) => r.key === options.report)!
  const metric = report.measures.find((m) => m.key === options.metric)!
  const patch = (next: Attr) => select({ ...options, ...next })
  const adjust = (w: Unit) => pick(ids.includes(w.id) ? ids.filter((x) => x !== w.id) : [...ids, w.id])
  const units = menu.offices.filter((w) =>
    [fullName(w), title("to_country", w.country), w.zone]
      .join(" ")
      .toLowerCase()
      .includes(term.trim().toLowerCase()),
  )
  const filtered = menu.filters.filter(
    (k) =>
      k in report.dimensions &&
      data?.report.key === report.key &&
      (data.facets[k]?.length || options["f_" + k]),
  )
  const goodDates =
    options.from_on &&
    options.through &&
    options.from_on <= options.through &&
    (Date.parse(options.through) - Date.parse(options.from_on)) / 86400000 <= 365
  const stale = ids.some((id) => !menu.offices.some((w) => w.id === id))
  const warning = stale
    ? t("机构权限有变化，请重新选择。", "Office access has changed. Select offices again.")
    : ids.length < 2
      ? t("请至少选择两处机构。", "Select at least two offices.")
      : !goodDates
        ? t("请选择连续的 1 至 366 天。", "Choose 1–366 consecutive days.")
        : ""
  const differentReport = data && data.report.key !== report.key
  const codes = [
    ...new Set([
      options.currency,
      workspace.base_currency,
      ...menu.offices.filter((w) => ids.includes(w.id)).map((w) => w.currency),
      ...Object.keys(geography?.currencies || {}).sort(),
    ]),
  ].filter(Boolean)
  return (
    <form
      className={"br-setup" + (close ? "" : " card")}
      onSubmit={(e) => {
        e.preventDefault()
        if (warning) return
        const values: Attr = { ...options, offices: ids.join(",") }
        for (const key in values) if (!values[key]) delete values[key]
        apply(values)
      }}
    >
      <div className="br-setup-body">
        <section>
          <div className="section-header">
            <h2>
              {t("选择机构", "Select offices")}{" "}
              <span>
                {ids.length} / {Math.min(menu.offices.length, menu.limit)}
              </span>
            </h2>
            {ids.length > 0 && (
              <button type="button" className="link" onClick={() => pick([])}>
                {t("清空选择", "Clear selection")}
              </button>
            )}
          </div>
          {menu.offices.length > 6 && (
            <label className="with-icon">
              <Search size={15} />
              <input
                type="search"
                aria-label={t("搜索机构", "Search offices")}
                placeholder={t("代码、名称、国家或地区", "Code, name, country or region")}
                value={term}
                onChange={(e) => set(e.target.value)}
              />
            </label>
          )}
          <div className="br-units">
            {units.map((w) => (
              <label key={w.id}>
                <input
                  type="checkbox"
                  name="office"
                  aria-label={fullName(w)}
                  value={w.id}
                  checked={ids.includes(w.id)}
                  disabled={!ids.includes(w.id) && ids.length >= menu.limit}
                  onChange={() => adjust(w)}
                />
                <span>
                  <b>{fullName(w)}</b>
                  <small>
                    {title("to_country", w.country)} · {w.zone} · {t(...roles[w.role])}
                  </small>
                </span>
                {w.id === workspace.id && <em>{t("当前", "Current")}</em>}
              </label>
            ))}
            {!units.length && <p className="hint">{t("未找到机构", "No matching offices")}</p>}
          </div>
          <p className="hint">
            {t(
              "仅显示同一法人内你有管理或审计权限的机构。各处按当地日期统计，交接双方的业务分别计数。",
              "Only offices you manage or audit within one company. Each uses local dates and counts its own handoffs.",
            )}
          </p>
        </section>
        <section>
          <h2>{t("比较口径", "How to compare")}</h2>
          <div className="br-fields">
            <label>
              {t("报表", "Report")}
              <select
                name="report"
                value={report.key}
                onChange={(e) =>
                  select(
                    optionsFor(
                      menu.reports.find((r) => r.key === e.target.value)!,
                      options,
                      workspace.base_currency,
                    ),
                  )
                }
              >
                {menu.reports.map((r) => (
                  <option key={r.key} value={r.key}>
                    {text(t, r.title)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("指标", "Measure")}
              <select
                name="metric"
                value={metric.key}
                onChange={(e) => patch({ metric: e.target.value })}
              >
                {report.measures.map((m) => (
                  <option value={m.key} key={m.key}>
                    {text(t, m.title)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("开始日期", "From")}
              <input
                name="from_on"
                type="date"
                required
                min="0002-01-01"
                max="9998-12-31"
                value={options.from_on}
                onChange={(e) => patch({ from_on: e.target.value })}
              />
            </label>
            <label>
              {t("结束日期", "Through")}
              <input
                name="through"
                type="date"
                required
                min="0002-01-01"
                max="9998-12-31"
                value={options.through}
                onChange={(e) => patch({ through: e.target.value })}
              />
            </label>
            <label>
              {t("日期口径", "Date basis")}
              <select name="by" value={options.by} onChange={(e) => patch({ by: e.target.value })}>
                {Object.entries(report.dates).map(([key, v]) => (
                  <option key={key} value={key}>
                    {text(t, v)}
                  </option>
                ))}
              </select>
            </label>
            {report.financial && (
              <label>
                {t("原币", "Original currency")}
                <select
                  required
                  name="currency"
                  value={options.currency}
                  onChange={(e) => patch({ currency: e.target.value })}
                >
                  {codes.map((code) => (
                    <option key={code}>{code}</option>
                  ))}
                </select>
              </label>
            )}
          </div>
          <div className="actions">
            {[7, 30, 90].map((days) => (
              <button
                type="button"
                key={days}
                className="link"
                onClick={() => patch({ from_on: day(1 - days), through: day() })}
              >
                {t("近 " + days + " 天", "Last " + days + " days")}
              </button>
            ))}
          </div>
          <p className="hint">{text(t, metric.note || report.note)}</p>
          {report.financial && (
            <p className="hint">
              {t(
                "仅汇总选定原币，不做汇率换算或内部往来抵销。",
                "Only the selected currency. No conversion or inter-office eliminations.",
              )}
            </p>
          )}
        </section>
        {filtered.length > 0 && (
          <details className="br-more" open={filtered.some((k) => options["f_" + k]) || undefined}>
            <summary>
              <SlidersHorizontal size={15} />
              {t("按业务条件筛选", "Filter by activity")}
            </summary>
            <div className="br-fields">
              {filtered.map((k) => {
                const key = "f_" + k
                const choices = data?.facets[k] || []
                return (
                  <label key={key}>
                    {text(t, report.dimensions[k])}
                    <select
                      name={key}
                      value={options[key] || ""}
                      onChange={(e) => patch({ [key]: e.target.value })}
                    >
                      <option value="">{t("全部", "All")}</option>
                      {options[key] && !choices.some((x) => x.key === options[key]) && (
                        <option value={options[key]}>{title(k, options[key])}</option>
                      )}
                      {choices.map((item) => (
                        <option key={item.key} value={item.key}>
                          {title(k, item.label)}
                        </option>
                      ))}
                    </select>
                  </label>
                )
              })}
            </div>
          </details>
        )}
        {!data || differentReport ? (
          <p className="br-note hint">
            {t(
              "运行对照后，可根据实际记录继续筛选。切换报表会重置业务筛选。",
              "Compare to see available filters. Changing reports clears activity filters.",
            )}
          </p>
        ) : null}
      </div>
      <footer className="br-submit">
        <span className="hint" role="status">
          {warning || t("同时对照此前相同天数。", "Includes the preceding period of equal length.")}
        </span>
        <div className="actions">
          {close && (
            <button className="btn" onClick={close} type="button">
              {t("取消", "Cancel")}
            </button>
          )}
          <button className="btn primary" disabled={!!warning} type="submit">
            <Check size={15} />
            {t("查看对照", "Compare offices")}
          </button>
        </div>
      </footer>
    </form>
  )
}
