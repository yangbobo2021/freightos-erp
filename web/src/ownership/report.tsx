// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Clock3, ChevronRight, Filter, RefreshCw } from "lucide-react"
import { useLang, useQuery } from "../api"
import { timestamp } from "../labels"
import { Empty, Load, Pager } from "../ui"
import { elapsed, type Report, type Group, type Example } from "./data"
import { AsOf, Filters, useFilters, WorkLink } from "./filters"
import { useFresh } from "../useFresh"

function Phase({ row: g, max, select }: { row: Group; max: number; select: () => void }) {
  const { t } = useLang()
  return (
    <button className="ow-group" type="button" onClick={select}>
      <span>
        <b>
          {t(...g.label)} · {t(...g.stage_label)}
        </b>
        <span className="ow-bar" aria-hidden>
          <i style={{ width: Math.max(0, (100 * g.late_seconds) / max) + "%" }} />
        </span>
      </span>
      <span>
        {g.count} {t("次", "stages")} · {t("仍在办 ", "open ")}
        {g.open}
      </span>
      <span>
        {t("平均停留 ", "Avg ")}
        {elapsed(t, g.seconds / g.count)}
      </span>
      <span className={g.late ? "ow-alert" : ""}>
        {t("超时 ", "Late ")}
        {g.late} · {elapsed(t, g.late_seconds)}
      </span>
      <ChevronRight size={15} />
    </button>
  )
}

function Sample({ row: x }: { row: Example }) {
  const { t } = useLang()
  return (
    <article className="ow-sample">
      <WorkLink row={x} phase={x.phase} />
      <div>
        <b>
          {t(...x.stage_label)} · {x.owner}
        </b>
        <span>
          {timestamp(x.start)} → {x.end ? timestamp(x.end) : t("现在", "Now")}
        </span>
        <span>
          {t("原目标 ", "Target ")}
          {timestamp(x.expected)}
        </span>
      </div>
      <div>
        <b className={x.late ? "ow-alert" : ""}>
          {t("停留 ", "Elapsed ")}
          {elapsed(t, x.seconds)}
          {x.late && " · " + t("超时 ", "Late ") + elapsed(t, x.late_seconds)}
        </b>
        <span>
          {t("分派 ", "Dispatch ")}
          {elapsed(t, x.dispatch_seconds)} · {t("等待 ", "Waiting ")}
          {elapsed(t, x.waiting_seconds)}
        </span>
        <span>
          {t("等待接手 ", "Handover ")}
          {elapsed(t, x.handover_seconds)} · {t("换人 ", "Owner changes ")}
          {x.changes}
        </span>
      </div>
    </article>
  )
}

function Results({ data: d, controls }: { data: Report; controls: ReturnType<typeof useFilters> }) {
  const { t } = useLang(),
    k = d.totals
  const max = Math.max(1, d.groups[0]?.late_seconds || 0)
  const cells = [
    [t("节点样本", "Stage visits"), d.count, t("历史不完整 ", "Partial history ") + (k.partial || 0)],
    [t("仍在办理", "Still open"), k.open || 0, t("已离开节点 ", "Ended ") + (k.ended || 0)],
    [
      t("超过原目标", "Over target"),
      k.late || 0,
      t("累计超时 ", "Time over ") + elapsed(t, k.late_seconds || 0),
    ],
    [
      t("交接请求", "Handovers requested"),
      k.requests || 0,
      t("实际换人 ", "Owner changes ") + (k.changes || 0),
    ],
  ] as const
  return (
    <>
      <div className="ow-stats">
        {cells.map(([label, n, note], i) => (
          <div key={label}>
            <span>{label}</span>
            <strong className={i === 2 && n ? "ow-alert" : ""}>{n}</strong>
            <span>{note}</span>
          </div>
        ))}
      </div>
      <div className="ow-strip">
        <span>
          {t(
            "以机构当地进入节点的日期筛选，换人不停表，重进另计。",
            "Filter by local stage entry date. Transfers keep the clock running. Re-entry starts a new visit.",
          )}
        </span>
        <AsOf time={d.as_of} zone={d.zone} />
      </div>
      {!d.groups.length ? (
        <Empty>{t("当前范围内没有节点样本", "No stage visits in this range")}</Empty>
      ) : (
        <>
          <div className="ow-report-title">
            <h2>
              <Filter size={17} />
              {t("按累计超时排序", "Ranked by time over target")}
            </h2>
            <small>{t("点击节点筛选明细", "Choose a stage to filter the details")}</small>
          </div>
          <div className="ow-groups">
            {d.groups.map((g) => (
              <Phase
                key={g.resource + "." + g.stage}
                row={g}
                max={max}
                select={() => controls.change({ resource: g.resource, stage: g.stage })}
              />
            ))}
          </div>
          <div className="ow-sums">
            <span>
              {t("待分派 ", "Dispatch ")}
              <b>{elapsed(t, k.dispatch_seconds || 0)}</b> · {t("超时 ", "Late ")}
              {elapsed(t, k.dispatch_late_seconds || 0)}
            </span>
            <span>
              {t("等待接手 ", "Handover ")}
              <b>{elapsed(t, k.handover_seconds || 0)}</b>
            </span>
            <span>
              {t("业务等待 ", "Waiting ")}
              <b>{elapsed(t, k.waiting_seconds || 0)}</b>
            </span>
          </div>
          <p className="ow-caveat">
            {t(
              "各项按实际经过时间计算。分派、等待接手和外部等待可能重叠。同票多项工作并行，累计时长无法代表整票耗时或人工工时。历史接管前的时长未知。",
              "Elapsed times can overlap across dispatch, handover and external waits. Parallel work means totals cannot be read as transit or labor hours. History before takeover is unknown.",
            )}
          </p>
          <div className="ow-report-title">
            <h2>
              <Clock3 size={17} />
              {t("节点明细", "Stage details")}
            </h2>
            <small>{t("点击编号查看该次责任记录", "Open a reference for the highlighted visit")}</small>
          </div>
          {d.results.map((x) => (
            <Sample key={x.phase} row={x} />
          ))}
          <Pager page={d.page} total={d.count} limit={d.size} onPage={controls.page} />
        </>
      )}
    </>
  )
}

export function DwellReport() {
  const { t } = useLang(),
    controls = useFilters(true)
  const { data, loading, error, retry } = useQuery<Report>(controls.endpoint)
  useFresh(retry)
  return (
    <section className="card ow-board" aria-busy={loading}>
      <div className="ow-toolbar">
        <h2>{t("停留与超时", "Dwell and delays")}</h2>
        <button className="icon" onClick={retry} aria-label={t("刷新分析", "Refresh analysis")}>
          <RefreshCw size={17} />
        </button>
      </div>
      <Filters analysis controls={controls} />
      {data ? <Results data={data} controls={controls} /> : <Load error={error} retry={retry} />}
    </section>
  )
}
