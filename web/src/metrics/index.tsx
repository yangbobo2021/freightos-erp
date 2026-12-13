// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState, useLayoutEffect, useRef } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { Info, RefreshCw, Sparkles } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { commercial } from "../labels"
import { Heading, Load, Spinner } from "../ui"
import { type Result, type Report, type Change, measure, text, interval } from "./data"
import { Metrics, Trend, Groups } from "./charts"
import { Valuation } from "./valuation"
import { Toolbar } from "./controls"
import { Records } from "./records"
import { SavedActions } from "./saved"
import "./metrics.css"

export default function Performance() {
  const { t, lang } = useLang(),
    { workspace, user, ask } = useApp()
  const can = commercial.includes(workspace.role)
  const [params, update] = useSearchParams()
  const meta = useQuery<{ reports: Report[] }>("performance?meta=1")
  const reports = meta.data?.reports
  const selected = params.get("report") || "volume"
  const tabs = useRef<HTMLElement>(null)
  const [overflow, indicate] = useState(false)
  useLayoutEffect(() => {
    const nav = tabs.current
    if (!nav?.parentElement || !reports) return
    const observer = new ResizeObserver(() => {
      const items = Array.from(nav.children) as HTMLElement[]
      const needed =
        items.reduce((w, el) => w + el.getBoundingClientRect().width, 0) +
        Math.max(items.length - 1, 0) * parseFloat(getComputedStyle(nav).columnGap)
      indicate(needed > nav.parentElement!.clientWidth)
    })
    observer.observe(nav.parentElement)
    for (const item of Array.from(nav.children)) observer.observe(item)
    return () => observer.disconnect()
  }, [reports, lang])
  useLayoutEffect(() => {
    const nav = tabs.current,
      current = nav?.querySelector<HTMLElement>("[aria-pressed=true]")
    if (!nav || !current || !nav.clientWidth) return
    const delta = current.getBoundingClientRect().left - nav.getBoundingClientRect().left
    if (delta < 0 || delta + current.clientWidth > nav.clientWidth)
      nav.scrollLeft += delta - (nav.clientWidth - current.clientWidth) / 2
  }, [reports, selected, overflow])
  const key = [workspace.id, user.id, workspace.role, selected].join(":")
  const query = new URLSearchParams(params)
  query.set("limit", "25")
  query.set("group_limit", "6")
  const result = useQuery<Result>("performance?" + query)
  const [last, setLast] = useState<{ key: string; data: Result }>()
  useEffect(() => {
    if (result.data) setLast({ key, data: result.data })
  }, [key, result.data])
  const r = result.data || (result.loading && last?.key === key ? last.data : null)
  const change: Change = (values, reset = false) => {
    // A browser history update commits before the router's transition renders.
    // Preserve any filter submitted in the gap before this second control changed.
    const next = new URLSearchParams(window.location.search)
    next.delete("page")
    if (reset) for (const k of ["group_page", "segment", "slice", "include"]) next.delete(k)
    for (const [k, v] of Object.entries(values))
      if (v) next.set(k, v)
      else next.delete(k)
    update(next, { replace: true })
  }
  function switchTo(next: Report) {
    const fresh = new URLSearchParams({ report: next.key })
    if (next.future === !!r?.report.future) {
      for (const k of ["from_on", "through", "grain"]) if (params.has(k)) fresh.set(k, params.get(k)!)
      for (const k of [
        "mode",
        "direction",
        "category",
        "customer",
        "from_country",
        "to_country",
        "lane",
        "origin",
        "destination",
        "equipment",
      ]) {
        if (next.dimensions[k] && params.has("f_" + k)) fresh.set("f_" + k, params.get("f_" + k)!)
      }
    }
    if (next.snapshot && r && (fresh.get("through") || "") > r.today) {
      fresh.delete("from_on")
      fresh.delete("through")
      fresh.delete("grain")
    }
    if (next.financial && r?.finance) {
      for (const k of ["valuation_on", "currency", "sheet"])
        if (params.has(k)) fresh.set(k, params.get(k)!)
    }
    update(fresh)
  }
  const m = r ? measure(r) : null
  const fail = result.error || meta.error
  return (
    <div className="metric-page">
      <Heading
        title={can ? t("经营分析", "Business analytics") : t("运营分析", "Operations analytics")}
        subtitle={
          r ? (
            <>
              <span>
                {r.office} · {r.zone}
              </span>
              <span>{t("对照期 ", "Comparison ") + interval(r.previous_from, r.previous_through)}</span>
            </>
          ) : (
            workspace.name
          )
        }
        actions={
          <>
            {r?.question_context && m && (
              <button
                className="btn ai"
                disabled={result.loading}
                onClick={() =>
                  ask({
                    report: {
                      context: r.question_context,
                      title: text(t, m.title) + " · " + text(t, r.report.dimensions[r.scope.group]),
                      intro:
                        interval(r.scope.from_on, r.scope.through) +
                        " · " +
                        text(t, r.report.dates[r.scope.by]) +
                        (r.scope.currency ? " · " + r.scope.currency : "") +
                        (r.scope.sheet ? t(" · 按表换算", " · Converted") : ""),
                    },
                  })
                }
              >
                <Sparkles size={15} />
                {t("追问报表", "Ask about report")}
              </button>
            )}
            {reports && (
              <SavedActions
                data={result.loading ? undefined : result.data}
                reports={reports}
                apply={(v) => update(v)}
              />
            )}
            {can && (
              <Link className="btn" to="/analytics/summary">
                {t("区间简报", "Period summary")}
              </Link>
            )}
            <button className="btn" onClick={() => result.retry()} disabled={result.loading}>
              {result.loading ? <Spinner /> : <RefreshCw size={15} />}
              {t("刷新", "Refresh")}
            </button>
          </>
        }
      />
      <div className="mt-reports">
        <nav ref={tabs} className="mt-tabs" aria-label={t("分析报表", "Reports")}>
          {reports?.map((item) => (
            <button key={item.key} aria-pressed={selected === item.key} onClick={() => switchTo(item)}>
              {text(t, item.title)}
            </button>
          ))}
        </nav>
        <select
          className={overflow ? "mt-list mt-overflow" : "mt-list"}
          aria-label={t("选择报表", "Choose report")}
          value={selected}
          onChange={(e) => {
            const next = reports?.find((item) => item.key === e.target.value)
            if (next) switchTo(next)
          }}
        >
          {reports?.map((item) => (
            <option key={item.key} value={item.key}>
              {text(t, item.title)}
            </option>
          ))}
        </select>
      </div>
      {fail ? (
        <div className="card mt-error">
          <Load
            error={fail}
            retry={() => {
              result.retry()
              meta.retry()
            }}
          />
          {params.has("sheet") && (
            <button className="btn" onClick={() => change({ sheet: "", currency: "" }, true)}>
              {t("切回原币", "Restore original currency")}
            </button>
          )}
          <button
            className="btn"
            onClick={() => update(reports?.some((x) => x.key === selected) ? { report: selected } : {})}
          >
            {t("重置条件", "Reset selection")}
          </button>
        </div>
      ) : !r || !m ? (
        <Load {...result} />
      ) : (
        <div aria-busy={result.loading} className="mt-sheet">
          <Toolbar data={r} change={change} />
          <Valuation data={r} change={change} />
          <Metrics data={r} change={change} />
          <div className="mt-duo">
            <Trend key={key} data={r} change={change} />
            <Groups data={r} change={change} page={Number(params.get("group_page")) || 1} />
          </div>
          <details className="mt-guide">
            <summary>
              <Info size={15} /> {t("统计口径", "Calculation basis")}　{text(t, m.note || r.report.note)}
            </summary>
            <div>
              <p>{text(t, r.report.note)}</p>
              {m.note && (
                <p>
                  {text(t, m.title)} · {text(t, m.note)}
                </p>
              )}
              <p>
                {t(
                  "对照期取此前相同天数。切换分组或点击趋势图只影响下方明细。横线表示没有可用数值。按最新业务记录重算。",
                  "The previous period has the same number of days. Select a group or date to narrow the detail table. Dashes indicate missing data. Results use the latest posted records.",
                )}
              </p>
              <small>
                {r.version} · {r.digest.slice(0, 12)}
              </small>
            </div>
          </details>
          <Records key={r.digest} data={r} change={change} page={Number(params.get("page")) || 1} />
        </div>
      )}
    </div>
  )
}
