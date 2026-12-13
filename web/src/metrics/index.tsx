// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { Info, RefreshCw } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { commercial } from "../labels"
import { Heading, Load, Spinner } from "../ui"
import { type Result, type Report, type Change, measure, text, interval } from "./data"
import { Metrics, Trend, Groups } from "./charts"
import { Toolbar } from "./controls"
import { Records } from "./records"
import "./metrics.css"

export default function Performance() {
  const { t } = useLang(),
    { workspace, user } = useApp()
  const can = commercial.includes(workspace.role)
  const [params, update] = useSearchParams()
  const meta = useQuery<{ reports: Report[] }>("performance?meta=1")
  const reports = meta.data?.reports
  const selected = params.get("report") || "volume"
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
    const next = new URLSearchParams(params)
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
      <nav className="mt-tabs" aria-label={t("分析报表", "Reports")}>
        {reports?.map((item) => (
          <button key={item.key} aria-pressed={selected === item.key} onClick={() => switchTo(item)}>
            {text(t, item.title)}
          </button>
        ))}
      </nav>
      {fail ? (
        <div className="card mt-error">
          <Load
            error={fail}
            retry={() => {
              result.retry()
              meta.retry()
            }}
          />
          <button className="btn" onClick={() => update({})}>
            {t("重置条件", "Reset selection")}
          </button>
        </div>
      ) : !r || !m ? (
        <Load {...result} />
      ) : (
        <div aria-busy={result.loading} className="mt-sheet">
          <Toolbar data={r} change={change} />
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
