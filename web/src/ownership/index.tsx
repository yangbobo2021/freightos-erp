// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useParams, useSearchParams } from "react-router-dom"
import {
  ChevronRight,
  Gauge,
  Inbox,
  ListChecks,
  RefreshCw,
  Settings2,
  UserRoundCheck,
} from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { leads, timestamp } from "../labels"
import { Empty, Heading, Load, Pager } from "../ui"
import { useFresh } from "../useFresh"
import { root, elapsed, owner, type Item, type List, type Phrase } from "./data"
import { AsOf, Filters, useFilters, WorkLink } from "./filters"
import { Activity } from "./activity"
import { Coverage } from "./forms"
import { DwellReport } from "./report"
import "./work.css"

const scopes: Record<string, Phrase> = {
  all: ["全部在办", "Open"],
  mine: ["我负责", "My work"],
  incoming: ["待我接手", "Offered to me"],
  dispatch: ["待分派", "To assign"],
  review: ["待复核", "Review"],
  waiting: ["等待中", "Waiting"],
  late: ["已超时", "Overdue"],
}

function Row({ row: x }: { row: Item }) {
  const { t } = useLang()
  const label = x.pending
    ? t("跟进交接", "Follow up handover")
    : x.reason === "review_gap"
      ? t("补充独立复核人", "Find independent reviewer")
      : x.capacity === "dispatch"
        ? t("安排经办人", "Assign a handler")
        : x.capacity === "review"
          ? t("复核原件", "Review source")
          : t("继续办理", "Continue")
  return (
    <article className="ow-row">
      <WorkLink row={x} />
      <div>
        <b>{t(...(x.current_stage_label || x.stage_label))}</b>
        {x.current_stage_label && (
          <span>
            {t("计时节点 · ", "Timed stage · ")}
            {t(...x.stage_label)}
          </span>
        )}
        <span>
          {t("已停留 ", "Elapsed ")}
          {elapsed(t, x.seconds)}
        </span>
      </div>
      <div>
        <b>{owner(t, x)}</b>
        <span>{x.pending ? t("待接手 · ", "Awaiting ") + x.pending.name : label}</span>
      </div>
      <div>
        <b className={x.late ? "ow-alert" : ""}>
          {x.late && t("超时 · ", "Late · ")}
          {timestamp(x.due)}
        </b>
        <span>
          {x.waiting
            ? t(...x.waiting_label)
            : x.pending && x.pending.respond_by === x.due
              ? t("交接回复期限", "Reply to offer by")
              : x.dispatch_by === x.due
                ? t("分派期限", "Dispatch by")
                : t("跟进期限", "Follow up by")}
        </span>
      </div>
      <Link to={x.path} className="link ow-source">
        {t("原业务", "Source")}
        <ChevronRight size={14} />
      </Link>
    </article>
  )
}
function Queue() {
  const { t } = useLang(),
    controls = useFilters(),
    { data: d, loading, error, retry } = useQuery<List>(controls.endpoint)
  useFresh(retry)
  const scope = controls.p.get("scope") || "all"
  return (
    <section className="card ow-board" aria-label={t("在办清单", "Open work")} aria-busy={loading}>
      <div className="ow-toolbar">
        <div className="ow-scopes">
          {Object.entries(scopes).map(([key, phrase]) => (
            <button
              key={key}
              aria-pressed={scope === key}
              onClick={() => controls.change({ scope: key === "all" ? "" : key })}
            >
              {t(...phrase)}{" "}
              <b className={key === "late" && d?.counts[key] ? "ow-alert" : ""}>
                {d ? d.counts[key] || 0 : "—"}
              </b>
            </button>
          ))}
        </div>
        <button className="icon" aria-label={t("刷新清单", "Refresh list")} onClick={retry}>
          <RefreshCw size={17} />
        </button>
      </div>
      <Filters controls={controls} types={d?.types || []} />
      {!d ? (
        <Load error={error} retry={retry} />
      ) : (
        <>
          <div className="ow-strip">
            <span>
              {t(
                "按最近行动期限排列。点击编号可核对责任、交接和等待。",
                "Nearest deadlines first. Select a reference to review ownership, transfers and waits.",
              )}
            </span>
            <AsOf time={d.as_of} zone={d.zone} />
          </div>
          {!!d.results.length && (
            <div className="ow-row ow-labels">
              <div>{t("编号与业务", "Reference")}</div>
              <div>{t("当前节点", "Stage")}</div>
              <div>{t("负责人和下一步", "Owner and next action")}</div>
              <div>{t("最早行动期限", "Action due")}</div>
              <div>{t("办理", "Open")}</div>
            </div>
          )}
          {d.results.map((x) => (
            <Row key={x.id} row={x} />
          ))}
          {!d.results.length && (
            <Empty
              action={
                <button className="btn" onClick={controls.clear}>
                  {t("查看全部在办", "Show open work")}
                </button>
              }
            >
              {scope === "incoming"
                ? t("没有等待你接手的工作", "No handovers awaiting you")
                : t("当前范围内没有在办事项", "No open work in this scope")}
            </Empty>
          )}
          <Pager page={d.page} total={d.count} limit={d.size} onPage={controls.page} />
        </>
      )}
    </section>
  )
}

export default function Responsibilities() {
  const { workspace } = useApp(),
    { t } = useLang(),
    { resource, id } = useParams(),
    [params] = useSearchParams()
  const lead = leads.includes(workspace.role)
  const tab = lead ? params.get("tab") || "queue" : "queue"
  const destination = (target: string) => {
    const next = new URLSearchParams()
    if (target === "analysis") next.set("tab", target)
    for (const key of ["q", "resource", "shipment", "stage"]) {
      const value = params.get(key)
      if (value) next.set(key, value)
    }
    return root + (next.size ? "?" + next.toString() : "")
  }
  if (resource && id)
    return (
      <div className="ow">
        <Activity resource={resource} id={id} />
      </div>
    )
  return (
    <div className="ow">
      <Heading
        title={t("责任与时效", "Work ownership")}
        subtitle={
          lead
            ? t(
                "核对每项工作由谁推进，跟踪交接和超时。",
                "Review ownership, handovers and delays across this office.",
              )
            : t("查看你需要推进或接手的工作。", "Review work you own or have been asked to take on.")
        }
        actions={
          <>
            <Link className="btn" to="/decisions">
              <Inbox size={16} />
              {t("待处理", "Action center")}
            </Link>
            {lead && (
              <Link className="btn" to="/teamwork">
                <UserRoundCheck size={16} />
                {t("团队分派", "Team assignments")}
              </Link>
            )}
          </>
        }
      />
      {lead && (
        <nav className="ow-tabs" aria-label={t("责任管理", "Ownership views")}>
          <Link to={destination("queue")} aria-current={tab === "queue" ? "page" : undefined}>
            <ListChecks size={17} />
            {t("在办清单", "Open work")}
          </Link>
          <Link to={destination("analysis")} aria-current={tab === "analysis" ? "page" : undefined}>
            <Gauge size={17} />
            {t("停留分析", "Dwell analysis")}
          </Link>
          <Link to={root + "?tab=roster"} aria-current={tab === "roster" ? "page" : undefined}>
            <Settings2 size={17} />
            {t("值班安排", "Duty roster")}
          </Link>
        </nav>
      )}
      {tab === "analysis" ? <DwellReport /> : tab === "roster" ? <Coverage /> : <Queue />}
    </div>
  )
}
