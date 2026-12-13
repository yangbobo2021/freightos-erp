// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { CalendarDays, ChevronDown, Filter, Search, X } from "lucide-react"
import { useLang } from "../api"
import { Modal, FormFooter } from "../ui"
import { type Result, type Change, type Attr, interval, text, useTitles } from "./data"

type Props = { data: Result; change: Change }
function Range({ data: r, change, close }: Props & { close: () => void }) {
  const { t } = useLang(),
    today = r.today
  const [start, from] = useState(r.scope.from_on),
    [end, until] = useState(r.scope.through)
  const relative = (date: string, offset: number) =>
    new Date(Date.parse(date) + offset * 86400000).toISOString().slice(0, 10)
  const day1 = today.slice(0, 8) + "01"
  const prev = relative(day1, -1)
  const periods = [
    [t("近 7 天", "Last 7 days"), relative(today, -6), today],
    [t("近 30 天", "Last 30 days"), relative(today, -29), today],
    [t("本月", "This month"), day1, today],
    [t("上月", "Last month"), prev.slice(0, 8) + "01", prev],
    [t("近 90 天", "Last 90 days"), relative(today, -89), today],
    [t("未来 30 天", "Next 30 days"), today, relative(today, 29)],
    [t("本年至今", "Year to date"), today.slice(0, 4) + "-01-01", today],
  ]
  const ok =
    start &&
    end &&
    (!r.report.snapshot || end <= today) &&
    start <= end &&
    (Date.parse(end) - Date.parse(start)) / 86400000 <= 365
  return (
    <Modal title={t("选择统计期间", "Reporting period")} close={close}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!ok) return
          change({ from_on: start, through: end, grain: "" }, true)
          close()
        }}
      >
        <div className="modal-body stack">
          <div className="actions">
            {periods
              .filter((period) => !r.report.snapshot || period[2] <= today)
              .map(([title, a, b]) => (
                <button
                  className={"btn " + (a === start && b === end ? "primary" : "")}
                  key={title}
                  type="button"
                  onClick={() => {
                    from(a)
                    until(b)
                  }}
                >
                  {title}
                </button>
              ))}
          </div>
          <div className="form-grid">
            <label>
              {t("开始日期", "From")}
              <input
                type="date"
                required
                name="from_on"
                value={start}
                onChange={(e) => from(e.target.value)}
              />
            </label>
            <label>
              {t("结束日期", "Through")}
              <input
                type="date"
                required
                name="through"
                max={r.report.snapshot ? today : undefined}
                value={end}
                onChange={(e) => until(e.target.value)}
              />
            </label>
          </div>
          <p className="hint">
            {r.zone} ·{" "}
            {t(
              "对比此前相同天数，首尾均包含在内。",
              "Dates are inclusive. Compare against the immediately preceding period of equal length.",
            )}
          </p>
        </div>
        <FormFooter
          close={close}
          busy={false}
          submit={t("应用期间", "Apply dates")}
          error={
            r.report.snapshot && end > today
              ? t("截止日不能晚于今天", "Choose a closing date through today")
              : !ok
                ? t("请选择 1 至 366 天", "Select a period of 1–366 days")
                : ""
          }
        />
      </form>
    </Modal>
  )
}

function Filters({ data: r, change, close }: Props & { close: () => void }) {
  const { t } = useLang(),
    title = useTitles()
  const fields = ["q", ...Object.keys(r.facets).map((k) => "f_" + k)]
  const [values, set] = useState<Attr>(Object.fromEntries(fields.map((k) => [k, r.scope[k] || ""])))
  const write = (k: string, v: string) => set((s) => ({ ...s, [k]: v }))
  return (
    <Modal title={t("筛选范围", "Filter records")} close={close} size="large">
      <form
        onSubmit={(e) => {
          e.preventDefault()
          change(Object.fromEntries(fields.map((k) => [k, values[k] || ""])), true)
          close()
        }}
      >
        <div className="modal-body stack">
          <label>
            {t("查找单据或分组名称", "Find a record or group")}
            <span className="find">
              <Search size={16} />
              <input
                type="search"
                name="q"
                value={values.q || ""}
                onChange={(e) => write("q", e.target.value)}
                maxLength={160}
              />
            </span>
          </label>
          <div className="form-grid">
            {Object.entries(r.facets).map(([k, f]) => (
              <label key={k}>
                {text(t, r.report.dimensions[k])}
                <select
                  name={"f_" + k}
                  value={values["f_" + k] || ""}
                  onChange={(e) => write("f_" + k, e.target.value)}
                >
                  <option value="">{t("不限", "Any")}</option>
                  {f.choices.map((v) => (
                    <option key={v.key} value={v.key}>
                      {title(k, v.label) + " (" + v.count + ")"}
                    </option>
                  ))}
                </select>
                {f.count > f.choices.length && (
                  <small>
                    {t(
                      "列出最常见值，可先按名称查找。",
                      "Top values shown. Search by name to narrow down.",
                    )}
                  </small>
                )}
              </label>
            ))}
          </div>
          <div className="actions">
            <button className="link" type="button" onClick={() => set({})}>
              {t("清空条件", "Clear filters")}
            </button>
            <small className="hint">
              {t(
                "选项旁为当前已应用条件下的本期记录数。",
                "Counts use filters already applied to the report.",
              )}
            </small>
          </div>
        </div>
        <FormFooter close={close} busy={false} submit={t("应用筛选", "Apply filters")} />
      </form>
    </Modal>
  )
}

export function Toolbar({ data: r, change }: Props) {
  const { t } = useLang(),
    title = useTitles()
  const [modal, set] = useState<"filter" | "period" | null>(null)
  const chips = Object.entries(r.scope).filter(([k, v]) => v && (k === "q" || k.startsWith("f_")))
  return (
    <>
      <div className="mt-toolbar">
        <div className="mt-fields">
          <select
            aria-label={t("统计日期口径", "Date basis")}
            value={r.scope.by}
            onChange={(e) => change({ by: e.target.value }, true)}
          >
            {Object.entries(r.report.dates).map(([k, v]) => (
              <option key={k} value={k}>
                {text(t, v)}
              </option>
            ))}
          </select>
          <button className="btn" onClick={() => set("period")}>
            <CalendarDays size={15} />
            {interval(r.scope.from_on, r.scope.through)}
            <ChevronDown size={14} />
          </button>
          <button className="btn" onClick={() => set("filter")}>
            <Filter size={15} />
            {t("筛选", "Filter")}
            {chips.length ? " · " + chips.length : null}
          </button>
        </div>
        <label className="mt-measure">
          {t("分析指标", "Measure")}
          <select
            aria-label={t("分析指标", "Measure")}
            value={r.scope.metric}
            onChange={(e) => change({ metric: e.target.value, include: "", group_page: "" })}
          >
            {r.report.measures.map((m) => (
              <option value={m.key} key={m.key}>
                {text(t, m.title) + (m.unit ? " · " + text(t, m.unit) : "")}
              </option>
            ))}
          </select>
        </label>
      </div>
      {chips.length > 0 && (
        <div className="mt-chips">
          {chips.map(([k, v]) => {
            const id = k.slice(2)
            const label =
              k === "q"
                ? v
                : text(t, r.report.dimensions[id]) +
                  " · " +
                  title(id, r.facets[id]?.choices.find((x) => x.key === v)?.label ?? v)
            return (
              <button key={k} onClick={() => change({ [k]: "" }, true)}>
                {label} <X size={13} />
              </button>
            )
          })}
        </div>
      )}
      {modal === "filter" && <Filters data={r} change={change} close={() => set(null)} />}
      {modal === "period" && <Range data={r} change={change} close={() => set(null)} />}
    </>
  )
}
