// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState } from "react"
import { ArrowLeft, ArrowUpRight, ChevronRight, ListFilter, Search, ShieldCheck } from "lucide-react"
import { useLang, useQuery } from "../api"
import { text, type Attr, type Measure, type Report } from "../metrics/data"
import { Flag, Spinner } from "../ui"
import "./catalog.css"

type Picked = { report: Report; measure: Measure }
type Run = (caption: string, fields: Attr, carry: boolean) => Promise<void>
type Context = { prior?: Attr; office: string; from?: string; busy: boolean; submit: Run }
const compact = (value: string) =>
  value
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[\s_.·/–-]/g, "")
const measures = (r: Report) => r.measures.map((measure) => ({ report: r, measure }))
const keyOf = ({ report, measure }: Picked) => report.key + "." + measure.key

function Definition({ item, prior, office, from, busy, submit }: Context & { item: Picked }) {
  const { t } = useLang()
  const { report: r, measure: m } = item
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    heading.current?.focus()
  }, [])
  const [carry, keep] = useState(!!prior)
  const [error, fail] = useState("")
  const [group, setGroup] = useState(
    prior && Object.hasOwn(r.dimensions, prior.group) ? prior.group : r.group,
  )
  const [by, setBy] = useState(
    prior?.report === r.key && Object.hasOwn(r.dates, prior.by) ? prior.by : Object.keys(r.dates)[0],
  )
  const saved = prior?.from_on && prior?.through
  const recent = r.future ? "ahead" : "month"
  const [period, setPeriod] = useState(saved ? "keep" : recent)
  const [start, setStart] = useState(prior?.from_on || "")
  const [end, setEnd] = useState(prior?.through || "")
  const incompatible =
    carry &&
    prior &&
    (Object.keys(prior).some((k) => k.startsWith("f_") && !Object.hasOwn(r.dimensions, k.slice(2))) ||
      (prior.currency && !r.financial))
  const periods: Attr = {
    ...(carry && saved ? { keep: t("保留 ", "Keep ") + prior.from_on + " – " + prior.through } : {}),
    today: t("今天", "Today"),
    week: t("本周至今", "Week to date"),
    month: t("本月至今", "Month to date"),
    previous: t("上个自然月", "Previous calendar month"),
    rolling: t("近 30 天", "Past 30 days"),
    ...(!r.snapshot ? { ahead: t("从今天起 30 天", "Next 30 days incl. today") } : {}),
    range: t("指定日期", "Custom dates"),
  }
  const active = Object.hasOwn(periods, period) ? period : recent
  const select = (label: string, options: Attr, value: string, update: (value: string) => void) => (
    <label>
      {label}
      <select
        aria-label={label}
        value={value}
        onChange={(e) => {
          fail("")
          update(e.target.value)
        }}
      >
        {Object.entries(options).map(([k, v]) => (
          <option key={k} value={k}>
            {text(t, v)}
          </option>
        ))}
      </select>
    </label>
  )
  const title = text(t, m.title)
  const subtitle = text(t, r.title)
  const style: Attr = {
    distinct: t("去重计数", "Distinct count"),
    count: t("记录数", "Record count"),
    observed: t("已填数值合计", "Sum of recorded values"),
    rate: t("占比", "Rate"),
    mean: t("平均值", "Mean"),
    ratio: t("比率", "Ratio"),
    sum: t("合计", "Total"),
  }
  const mode = style[m.mode]
  const unit = m.unit === "¤" ? t("按币种", "By currency") : text(t, m.unit)
  return (
    <form
      className="catalog-definition"
      onSubmit={async (e) => {
        e.preventDefault()
        if (busy || incompatible) return
        fail("")
        const fields: Attr = { report: r.key, metric: m.key, group, by, period: active }
        if (active === "range") {
          fields.from_on = start
          fields.through = end
        }
        const caption = [
          subtitle,
          title,
          active === "range" ? start + " – " + end : periods[active],
          text(t, r.dimensions[group]),
        ].join(" · ")
        try {
          await submit(caption, fields, carry)
        } catch (e) {
          fail((e as Error).message)
        }
      }}
    >
      <div className="catalog-heading">
        <small>{subtitle}</small>
        <h3 tabIndex={-1} ref={heading}>
          {title}
        </h3>
        <span>{[mode, unit].filter(Boolean).join(" · ")}</span>
        {m.note && <b>{text(t, m.note)}</b>}
        <p>{text(t, r.note)}</p>
      </div>
      <fieldset disabled={busy} className="catalog-controls">
        <legend>{t("核对范围", "Check scope")}</legend>
        <div className="catalog-scope">
          <b>{office}</b>
          {prior ? (
            <label>
              <input
                type="checkbox"
                checked={carry}
                onChange={(e) => {
                  const checked = e.target.checked
                  keep(checked)
                  fail("")
                  if (!checked && period === "keep") setPeriod(recent)
                }}
              />
              <span>
                {t("沿用上次筛选和计价", "Keep previous filters and valuation")}
                {from && <small>{from}</small>}
              </span>
            </label>
          ) : (
            <p>
              {from
                ? t(
                    "将按机构查询，不带入当前记录。",
                    "The office query excludes the current record filter.",
                  ) +
                  " " +
                  from
                : t("按本机构记录查询", "Office records")}
            </p>
          )}
          {incompatible && (
            <Flag danger>
              {t(
                "上次有不适用的条件。可取消沿用，按当前机构重新查询。",
                "Some filters do not apply. Uncheck to start a new office query.",
              )}
            </Flag>
          )}
        </div>
        {select(t("日期口径", "Date basis"), r.dates, by, setBy)}
        {select(t("统计期间", "Period"), periods, active, setPeriod)}
        {active === "range" && (
          <div className="catalog-range">
            <label>
              {t("开始日期", "Start date")}
              <input
                aria-label={t("开始日期", "Start date")}
                type="date"
                required
                max={end || undefined}
                value={start}
                onChange={(e) => setStart(e.target.value)}
              />
            </label>
            <label>
              {t("截止日期", "End date")}
              <input
                aria-label={t("截止日期", "End date")}
                type="date"
                required
                min={start || undefined}
                value={end}
                onChange={(e) => setEnd(e.target.value)}
              />
            </label>
          </div>
        )}
        {select(t("分组方式", "Group by"), r.dimensions, group, setGroup)}
      </fieldset>
      {error && <Flag danger>{error}</Flag>}
      <button disabled={busy || !!incompatible} className="btn primary" type="submit">
        {busy ? <Spinner /> : <ListFilter size={16} />}
        {t("查询指标", "Run query")}
      </button>
    </form>
  )
}

export function MetricCatalog({ back, ...context }: Context & { back: () => void }) {
  const { t } = useLang()
  const { data, error, retry, loading } = useQuery<{ reports: Report[] }>("performance?meta=1")
  const [picked, choose] = useState<Picked>()
  const [term, search] = useState("")
  const [filter, show] = useState("")
  const reports = data?.reports || []
  const current = reports.find((r) => r.key === filter)
  const all = reports.flatMap(measures)
  const tokens = term.trim().split(/\s+/).map(compact).filter(Boolean)
  const list = current ? measures(current) : all
  const found = list.filter(({ report, measure }) => {
    const labels = compact([report.title, measure.title].join("|"))
    return tokens.every((token) => labels.includes(token))
  })
  const selected = picked && all.find((row) => keyOf(row) === keyOf(picked))
  const browsing = !!current || tokens.length > 0
  return (
    <section className="measure-catalog" aria-label={t("查找指标", "Find a measure")}>
      <div className="catalog-bar">
        <button
          className="plain"
          disabled={context.busy}
          type="button"
          onClick={() => (selected ? choose(undefined) : back())}
        >
          <ArrowLeft size={16} />
          {selected ? t("返回指标列表", "Back to measures") : t("返回提问", "Back to questions")}
        </button>
        <small>
          <ShieldCheck size={14} />
          {t("仅在本机构查询", "Local records only")}
        </small>
      </div>
      {error ? (
        <div className="catalog-fault">
          <Flag danger>{error}</Flag>
          <button className="btn" onClick={retry}>
            {t("重试", "Retry")}
          </button>
        </div>
      ) : !data && loading ? (
        <Spinner />
      ) : selected ? (
        <Definition key={keyOf(selected)} item={selected} {...context} />
      ) : (
        <>
          <div className="catalog-filter">
            <label>
              <Search size={17} />
              <input
                type="search"
                aria-label={t("搜索指标", "Search measures")}
                autoFocus
                value={term}
                placeholder={t("查指标或报表，中英文均可", "Measure or report in either language")}
                maxLength={120}
                onChange={(e) => search(e.target.value)}
              />
            </label>
            <select
              aria-label={t("筛选报表", "Filter reports")}
              value={filter}
              onChange={(e) => show(e.target.value)}
            >
              <option value="">{t("全部报表", "All reports")}</option>
              {reports.map((r) => (
                <option key={r.key} value={r.key}>
                  {text(t, r.title)}
                </option>
              ))}
            </select>
          </div>
          <div className="catalog-count" role="status">
            {browsing
              ? t(found.length + " 个指标", found.length + " measures")
              : t(
                  reports.length + " 张报表 · " + all.length + " 个指标",
                  reports.length + " reports · " + all.length + " measures",
                )}
          </div>
          <div className="catalog-results" key={filter + ":" + term}>
            {!browsing
              ? reports.map((r) => (
                  <button type="button" className="catalog-row" key={r.key} onClick={() => show(r.key)}>
                    <span>
                      <b>{text(t, r.title)}</b>
                      <small>
                        {r.measures
                          .slice(0, 3)
                          .map((m) => text(t, m.title))
                          .join(" · ")}
                      </small>
                    </span>
                    <span>
                      {r.measures.length}
                      <ChevronRight size={16} />
                    </span>
                  </button>
                ))
              : found.map((item) => (
                  <button
                    type="button"
                    className="catalog-row"
                    key={keyOf(item)}
                    onClick={() => choose(item)}
                  >
                    <span>
                      <b>{text(t, item.measure.title)}</b>
                      <small>{text(t, item.report.title)}</small>
                    </span>
                    <ArrowUpRight size={16} />
                  </button>
                ))}
            {!found.length && (
              <div className="catalog-fault">
                <p>
                  {t(
                    "该范围未找到指标。试试报表名称或更短的关键词。",
                    "No match here. Try a report name or shorter keywords.",
                  )}
                </p>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    search("")
                    show("")
                  }}
                >
                  {t("查看全部报表", "See all reports")}
                </button>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  )
}
