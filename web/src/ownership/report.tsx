// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Clock3, ChevronRight, Filter, RefreshCw } from "lucide-react"
import { useLang, useQuery } from "../api"
import { timestamp } from "../labels"
import { Empty, Load, Pager } from "../ui"
import { elapsed, type Report, type Group, type Example } from "./data"
import { AsOf, Filters, useFilters, WorkLink } from "./filters"
import { useFresh } from "../useFresh"

function Phase({
  row: g,
  max,
  select,
  order,
}: {
  row: Group
  max: number
  select: () => void
  order: Report["order"]
}) {
  const { t } = useLang()
  return (
    <button className="ow-group" type="button" onClick={select}>
      <span>
        <b>
          {t(...g.label)} · {t(...g.stage_label)}
        </b>
        <span className="ow-bar" aria-hidden>
          <i style={{ width: Math.max(0, (100 * g[order]) / max) + "%" }} />
        </span>
      </span>
      <span>
        {g.count} {t("次", "stages")} · {t("仍在办 ", "open ")}
        {g.open}
      </span>
      <span>
        {g.measured && g.mean_seconds !== null && g.p90_seconds !== null ? (
          <>
            {t("办结均值 ", "Avg closed ")}
            {elapsed(t, g.mean_seconds)}
            <small>
              P90 {elapsed(t, g.p90_seconds)} · {g.measured}
              {t(" 次", " visits")}
            </small>
          </>
        ) : (
          t("暂无完整办结样本", "No complete visits")
        )}
      </span>
      <span className={g[order] || (order === "late_seconds" && g.late) ? "ow-alert" : ""}>
        {order === "late_seconds"
          ? t("超时 ", "Late ") + g.late + " · "
          : order === "dispatch_late_seconds"
            ? t("分派超时 ", "Dispatch over ")
            : t("交接超时 ", "Handover over ")}
        {elapsed(t, g[order])}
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
        {x.current_stage_label && (
          <span>
            {t("当前状态 · ", "Current status · ")}
            {t(...x.current_stage_label)}
          </span>
        )}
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
          {x.late_requests > 0 && (
            <b className="ow-alert">
              {t(" · 交接超时 ", " · Late handover ")}
              {elapsed(t, x.handover_late_seconds)}
            </b>
          )}
        </span>
      </div>
    </article>
  )
}

function Results({ data: d, controls }: { data: Report; controls: ReturnType<typeof useFilters> }) {
  const { t } = useLang(),
    k = d.totals
  const max = Math.max(1, d.groups[0]?.[d.order] || 0)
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
              {d.order === "handover_late_seconds"
                ? t("按交接超时排序", "Ranked by handover delay")
                : d.order === "dispatch_late_seconds"
                  ? t("按分派超时排序", "Ranked by dispatch delay")
                  : t("按累计超时排序", "Ranked by time over target")}
            </h2>
            <small>{t("点击节点筛选明细", "Choose a stage to filter the details")}</small>
          </div>
          <div className="ow-groups">
            {d.groups.map((g) => (
              <Phase
                key={g.resource + "." + g.stage}
                row={g}
                max={max}
                order={d.order}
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
              <b>{elapsed(t, k.handover_seconds || 0)}</b> · {t("超时 ", "Late ")}
              {k.late_requests || 0}
              {t(" 次 ", " × ")}
              {elapsed(t, k.handover_late_seconds || 0)}
            </span>
            <span>
              {t("业务等待 ", "Waiting ")}
              <b>{elapsed(t, k.waiting_seconds || 0)}</b>
            </span>
          </div>
          <p className="ow-caveat">
            {t(
              "均值和 P90 只统计从进入到离开全程可查的节点。P90 表示至少 90% 的办结样本在该时长内完成。接管前时长未知。分派、交接、等待可能重叠，同票任务可并行，累计时长不能当作整票耗时或工时。",
              "Mean and P90 use only completed visits observed from entry. At least 90% finished within P90. Time before takeover is unknown. Dispatch, handover and waits may overlap. Parallel work makes cumulative time unsuitable for shipment or labor hours.",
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
