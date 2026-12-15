// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ChevronLeft, ChevronRight, ArrowDownUp, ChartColumn } from "lucide-react"
import { useLang } from "../api"
import {
  type Result,
  type Change,
  type Period,
  type Measure,
  type Datum,
  format,
  text,
  measure,
  difference,
  base,
  interval,
  titles,
  useTitles,
} from "./data"

const highlights: Record<string, string[]> = {
  volume: ["jobs", "planned", "kg", "cbm"],
  service: ["eta_hit", "etd_hit", "missing_arr", "dwell"],
  tasks: ["overdue", "pending", "urgent", "ontime"],
  cases: ["overdue", "active", "response", "punctual"],
  profit: ["profit", "margin_pct", "revenue", "cost"],
  postings: ["cash", "cash_AR", "settled_AR", "settled_AP"],
  contractcost: ["planned", "unmatched", "actual", "variance"],
  feecheck: ["gaps", "missing_ar", "missing_ap", "ready_pct"],
  billflow: ["unbilled", "unbilled_jobs", "wait_days", "billed_pct"],
  costs: ["unpaid_AR", "unpaid_AP", "overdue_AR", "overdue_AP"],
  aging: ["balance", "overdue", "late30", "older"],
  payable_age: ["balance", "overdue", "late30", "older"],
  quotes: ["conversion", "offers", "accepted", "turnaround"],
  modeluse: ["requests", "returned", "failed", "response_rate"],
  intake: ["routed", "originals", "adoption", "waiting"],
  advice: ["adoption", "conversion", "on_time", "settled"],
  air: ["confirmed", "orders", "actual_response", "time_coverage"],
  flights: ["kg", "airborne", "carried", "arr_ontime"],
  ocean: ["acceptance", "converted", "first_response", "automation"],
  forward: ["bookings", "confirmed", "watch", "history"],
  sailings: ["arr_original", "arr_current", "changed", "arr_missing"],
}
type Props = { data: Result; change: Change }
export function Metrics({ data: r, change }: Props) {
  const { t } = useLang()
  const actual = ["actual_profit", "actual_margin_pct", "actual_jobs", "incomplete_jobs"]
  const list =
    r.report.key === "profit" && actual.includes(r.scope.metric)
      ? actual
      : highlights[r.report.key] || r.report.measures.slice(0, 4).map((m) => m.key)
  const keys = list.includes(r.scope.metric) ? list : [r.scope.metric, ...list.slice(0, 3)]
  return (
    <div className="mt-kpis card">
      {keys.map((k) => {
        const m = r.report.measures.find((m) => m.key === k)!
        const v = r.current.measures[k],
          prior = r.previous.measures[k]
        return (
          <button
            key={k}
            aria-pressed={r.scope.metric === k}
            onClick={() => change({ metric: k, include: "", group_page: "" })}
          >
            <span>
              {text(t, m.title)}
              {m.unit && m.unit !== "%" && <em> · {text(t, m.unit)}</em>}
            </span>
            <b>{format(m, v.value, t, m.unit === "%")}</b>
            <small>{t("上期 ", "Previous ") + format(m, prior.value, t, m.unit === "%")}</small>
            {v.sum !== undefined ? (
              <small>{base(v, t, m)}</small>
            ) : (
              v.n !== r.current.count && (
                <small>
                  {t("有记录 ", "Recorded ")}
                  {v.n}/{r.current.count}
                </small>
              )
            )}
          </button>
        )
      })}
    </div>
  )
}

function titleOf(p: Period, m: Measure, t: ReturnType<typeof useLang>["t"], snapshot: boolean) {
  return (
    (snapshot ? t("截至 ", "As of ") + p.end : interval(p.start, p.end)) +
    " · " +
    format(m, p.current.value, t) +
    " · " +
    t("上期 ", "Previous ") +
    format(m, p.previous.value, t)
  )
}

function axisLabel(n: number) {
  if (n === 0) return "0"
  return new Intl.NumberFormat("en-US", {
    notation: Math.abs(n) >= 10000 ? "compact" : "standard",
    maximumSignificantDigits: 3,
  }).format(n)
}
const fraction = (n: number) => Math.max(0, Math.min(100, n))
export function Trend({ data: r, change }: Props) {
  const { t } = useLang()
  const [hover, set] = useState<string>("")
  const m = measure(r)
  const values = r.trend.flatMap((p) => [Number(p.current.value), Number(p.previous.value)])
  const high = Math.max(0, ...values),
    low = Math.min(0, ...values)
  const delta = high - low || 1
  const multiple = Math.pow(10, Math.floor(Math.log10(delta)))
  const gap =
    [0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10].find(
      (v) =>
        v * multiple >= delta / 4 && (!Number.isInteger(delta) || m.places !== 0 || v * multiple >= 1),
    ) || 10
  const tick = gap * multiple
  const bottom = Math.floor(low / tick) * tick
  const top = Math.max(Math.ceil(high / tick) * tick, high === low ? tick : 0)
  const ticks = Array.from(
    { length: Math.round((top - bottom) / tick) + 1 },
    (_, i) => bottom + tick * i,
  )
  const position = (v: number) => fraction(((v - bottom) / (top - bottom)) * 100)
  const zero = position(0),
    n = r.trend.length,
    step = Math.max(1, Math.ceil(n / 6))
  const selected = r.trend.find((x) => x.start === r.selection.slice)
  const focus = r.trend.find((x) => x.start === hover) || selected
  const v = focus?.current || r.current.measures[m.key]
  const prior = focus?.previous || r.previous.measures[m.key]
  const ratio = ["rate", "mean", "ratio"].includes(m.mode)
  const closing = r.report.snapshot
  return (
    <section className="card mt-trend">
      <div className="card-header">
        <h2>
          <ChartColumn size={17} />
          {closing ? t("期末趋势", "Closing balances") : t("趋势", "Trend")}
        </h2>
        <div className="mt-grain">
          {Object.entries(titles(t)).map(([key, label]) => (
            <button
              key={key}
              aria-pressed={key === r.scope.grain}
              onClick={() => change({ grain: key, slice: "" })}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="mt-chart-top">
        <div>
          <span>
            {closing
              ? focus?.end || r.scope.through
              : focus
                ? interval(focus.start, focus.end)
                : t("本期", "Current")}
          </span>
          <strong>{format(m, v.value, t)}</strong>
        </div>
        <div>
          <span>
            {closing
              ? focus?.previous_end || r.previous_through
              : focus
                ? interval(focus.previous_start, focus.previous_end)
                : t("上期", "Previous")}
          </span>
          <strong>{format(m, prior.value, t)}</strong>
        </div>
        <div>
          <span>{t("变化", "Change")}</span>
          <strong>{difference(m, v.value, prior.value, t)}</strong>
        </div>
      </div>
      <div className="trend mt-graph" role="group" aria-label={t("趋势图", "Trend chart")}>
        <div className="mt-ticks">
          {ticks.map((v, i) => (
            <span key={i} style={{ bottom: position(v) + "%" }}>
              {axisLabel(v)}
            </span>
          ))}
        </div>
        <div className="mt-scroll">
          <div className="mt-plot" style={{ minWidth: n * 14 }} onMouseLeave={() => set("")}>
            {ticks.map((v, i) => (
              <i
                key={i}
                className={Math.abs(v) < tick / 100 ? "zero" : ""}
                style={{ bottom: position(v) + "%" }}
              />
            ))}
            <svg viewBox={"0 0 " + n * 100 + " 100"} preserveAspectRatio="none" aria-hidden>
              {r.trend.map((p, i) => {
                const a = r.trend[i - 1]?.previous.value,
                  b = p.previous.value
                return a != null && b !== null ? (
                  <line
                    key={i}
                    x1={i * 100 - 50}
                    x2={i * 100 + 50}
                    y1={100 - position(Number(a))}
                    y2={100 - position(Number(b))}
                    stroke="#d08b40"
                    strokeDasharray="4 3"
                    strokeWidth={1.7}
                    vectorEffect="non-scaling-stroke"
                  />
                ) : null
              })}
            </svg>
            {r.trend.map((p, i) => {
              const chosen = p.start === selected?.start
              const value = position(Number(p.current.value))
              const prev = position(Number(p.previous.value))
              const show = i === 0 || i === n - 1 || (i % step === 0 && i < n - step)
              return (
                <button
                  key={p.start}
                  aria-pressed={chosen}
                  aria-label={titleOf(p, m, t, closing)}
                  className={hover === p.start ? "focus" : ""}
                  onMouseEnter={() => set(p.start)}
                  onFocus={() => set(p.start)}
                  onBlur={() => set("")}
                  onClick={() => change({ slice: chosen ? "" : p.start })}
                >
                  {p.current.value != null && (
                    <i
                      className={"mt-bar " + (value < zero ? "negative" : "")}
                      style={{
                        height: Math.abs(value - zero) + "%",
                        bottom: Math.min(value, zero) + "%",
                      }}
                    />
                  )}
                  {p.previous.value != null && <i className="mt-dot" style={{ bottom: prev + "%" }} />}
                  {show && <small>{(closing ? p.end : p.start).slice(5)}</small>}
                </button>
              )
            })}
          </div>
        </div>
      </div>
      <div className="mt-foot">
        {ratio ? base(v, t, m) : t("本期记录 ", "Records ") + (focus?.count ?? r.current.count)} ·{" "}
        {t("选择日期查看构成", "Select a date for its records")}
      </div>
    </section>
  )
}

function formatRank(stat: Datum, m: Measure, t: ReturnType<typeof useLang>["t"]) {
  return format(m, stat.value, t, m.unit === "%")
}
export function Groups({ data: r, change, page }: { data: Result; change: Change; page: number }) {
  const { t } = useLang(),
    title = useTitles()
  const m = measure(r)
  const per = 6,
    last = Math.ceil(r.group_count / per)
  const peak = Math.max(0, ...r.groups.map((g) => Math.abs(Number(g.current.value)))) || 1
  const labels = [
    ["high", t("指标降序", "Highest")],
    ["low", t("指标升序", "Lowest")],
    ["count", t("记录数", "Records")],
    ["label", t("名称", "Name")],
  ]
  return (
    <section className="card mt-ranking">
      <header className="card-header">
        <select
          aria-label={t("分组维度", "Group by")}
          value={r.scope.group}
          onChange={(e) => change({ group: e.target.value, segment: "", group_page: "" })}
        >
          {Object.entries(r.report.dimensions).map(([k, l]) => (
            <option value={k} key={k}>
              {t("按", "By ") + text(t, l)}
            </option>
          ))}
        </select>
        <label className="mt-sort">
          <ArrowDownUp size={14} />
          <select
            value={r.scope.sort}
            aria-label={t("分组排序", "Group order")}
            onChange={(e) => change({ sort: e.target.value, group_page: "" })}
          >
            {labels.map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
        </label>
      </header>
      <div className="mt-rank-heading">
        <span>{text(t, r.report.dimensions[r.scope.group])}</span>
        <span>{t("本期", "Current")}</span>
        <span>{t("上期", "Prior")}</span>
      </div>
      {r.groups.map((g) => (
        <button
          key={g.key}
          aria-pressed={r.selection.segment === g.key}
          className="mt-rank"
          onClick={() => change({ segment: r.selection.segment === g.key ? "" : g.key })}
        >
          <span>
            <strong title={title(r.scope.group, g.label)}>{title(r.scope.group, g.label)}</strong>
            <i style={{ width: (Math.abs(Number(g.current.value)) / peak) * 100 + "%" }} />
          </span>
          <span>{formatRank(g.current, m, t)}</span>
          <span>{formatRank(g.previous, m, t)}</span>
        </button>
      ))}
      {!r.groups.length && (
        <p className="mt-none">{t("所选期间无分组数据", "No groups in this period")}</p>
      )}
      <div className="mt-foot">
        <span>{t("共 " + r.group_count + " 组", r.group_count + " groups")}</span>
        {last > 1 && (
          <div className="actions">
            <button
              className="icon"
              disabled={page === 1}
              aria-label={t("上一组", "Prior groups")}
              onClick={() => change({ group_page: String(page - 1) })}
            >
              <ChevronLeft />
            </button>
            {page} / {last}
            <button
              className="icon"
              disabled={page >= last}
              aria-label={t("下一组", "Next groups")}
              onClick={() => change({ group_page: String(page + 1) })}
            >
              <ChevronRight />
            </button>
          </div>
        )}
      </div>
    </section>
  )
}
