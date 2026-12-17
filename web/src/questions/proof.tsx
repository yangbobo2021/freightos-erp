// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight, CornerDownRight, Files, ListTree } from "lucide-react"
import { Link } from "react-router-dom"
import { useApp, useLang } from "../api"
import type { BusinessDefinition } from "../companion/guidance"
import type { Prompt } from "../decisions"
import { Prepare } from "../studio"
import { WorkPlan, type Plan } from "../companion/plan"
import "./proof.css"

type Evidence = {
  label: string
  value: string
  note: string
  to?: string
  ask?: string
  prior?: string
  window?: "late" | "today" | "future" | "none"
  nature?: "task" | "signal"
  deadline?: string
  step?: string
  priority?: number
  reason?: string
  away?: boolean
  overlap?: boolean
}

export interface Proof {
  destination?: string
  title: string
  definitions?: BusinessDefinition[]
  matching_note?: string
  live_answer?: string
  rfq?: {
    total?: number
    priority?: { to: string; total: number; overdue: number; today: number }
  }
  schedule?: Plan
  agenda?: {
    total: number
    summary: string
    date: string
    tasks: number
    reminders: number
    today: number
    late: number
  }
  shipment?: number
  tracking?: boolean
  comparison?: boolean
  attention?: { label: string; to: string } | null
  changed?: boolean
  office: string
  zone: string
  as_of: string
  to: string
  context: string
  preset?: Record<string, string>
  notes: string[]
  rows: Evidence[]
  options: string[]
  records?: Evidence[]
  report?: {
    metric: string
    total: number
    group: string
    expanded: boolean
    matched?: number | null
    matching?: string
    measure: string
    value: string | null
    sample: number
    scope: Record<string, string>
    digest: string
  }
  plan: Prompt | null
}

function Worklist({
  proof,
  leave,
  adjust,
}: {
  proof: Proof
  leave: () => void
  adjust?: (text: string) => void
}) {
  const { t } = useLang()
  const { agenda, rows } = proof
  if (!agenda) return null
  return (
    <section
      className="answer-basis pf-worklist"
      aria-label={proof.schedule?.team ? t("团队工作量", "Team workload") : t("我的待办", "My worklist")}
    >
      <div className="pf-worklist-top">
        <b>{proof.rfq?.priority ? t("本人待跟进", "My follow-ups") : proof.title}</b>
        <Link to={proof.to} onClick={leave}>
          {agenda.total
            ? t("查看全部 " + agenda.total + " 项", "View all " + agenda.total)
            : t("打开待处理事项", "Open action center")}
          <ArrowUpRight size={14} />
        </Link>
      </div>
      <p className="basis-at">
        {proof.office} · {proof.as_of.slice(0, 16).replace("T", " ")} · {proof.zone}
      </p>
      {proof.schedule && (
        <WorkPlan
          plan={proof.schedule}
          leave={leave}
          ask={(text) => adjust?.(text)}
          disabled={!adjust}
        />
      )}
      {proof.notes.map((note, i) => (
        <p className={proof.changed && !i ? "change-note" : ""} key={i}>
          {note}
        </p>
      ))}
      {!!rows.length && (
        <ol>
          {rows.map((row, i) => (
            <li key={i}>
              <Link to={row.to!} onClick={leave}>
                <span className="pf-item-meta">
                  <span className={"pf-due-" + row.window}>{row.deadline}</span>
                  {row.note && <time>{row.note}</time>}
                  {row.priority === 0 && <b>{t("紧急", "Urgent")}</b>}
                  {row.away && <b>{t("需核对交接", "Check cover")}</b>}
                  {row.overlap && <b>{t("同一时刻", "Coincident")}</b>}
                </span>
                <span className="pf-item-title">{row.value}</span>
                <span className="pf-item-ref">
                  {row.nature === "task" ? t("任务", "Task") : t("提醒", "Reminder")} · {row.label}
                </span>
                <ArrowUpRight size={15} />
              </Link>
              {row.reason && <p>{row.reason}</p>}
              {row.nature === "signal" && row.step && <p>{row.step}</p>}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

export function EvidencePanel({
  proof,
  active,
  busy,
  ask,
  planAction,
  close,
}: {
  proof: Proof
  active: boolean
  busy: boolean
  ask: (text: string) => void
  planAction?: (text: string) => void
  close: () => void
}) {
  const { t } = useLang()
  const { refresh } = useApp()
  if (proof.agenda)
    return <Worklist proof={proof} leave={close} adjust={active && !busy ? planAction : undefined} />
  const go = () => {
    if (proof.attention) refresh()
    close()
  }
  const report = proof.report
  const lines = (list: Evidence[]) => (
    <ul>
      {list.map((r, i) => {
        const fields = (
          <>
            <b>{r.label}</b>
            <strong>{r.value}</strong>
            {!!r.note && <small>{r.note}</small>}
          </>
        )
        return (
          <li key={i}>
            {r.to ? (
              <Link onClick={go} to={r.to}>
                {fields}
                <ArrowUpRight size={14} />
              </Link>
            ) : (
              <div>{fields}</div>
            )}
            {r.prior && (
              <Link to={r.prior} className="basis-prior" onClick={go}>
                {t("核对上期明细", "Previous records")} <ArrowUpRight size={13} />
              </Link>
            )}
            {active && !!r.ask && (
              <button
                type="button"
                className="plain"
                onClick={() => ask(r.ask!)}
                disabled={busy}
                aria-label={t("追问 ", "Ask about ") + r.ask}
              >
                <CornerDownRight size={14} /> {r.ask}
              </button>
            )}
          </li>
        )
      })}
    </ul>
  )
  return (
    <section className="answer-basis" aria-label={t("回答依据", "Answer evidence")}>
      <div className="basis-caption">
        <ListTree size={15} />
        <b>{proof.title}</b>
      </div>
      {proof.rows.length > 0 && lines(proof.rows)}
      {(report || proof.tracking) && !!proof.records?.length && (
        <details open={report?.expanded}>
          <summary>
            {report ? (
              <>
                {report.matched != null
                  ? report.scope.report === "cases"
                    ? t("命中工单", "Matching cases")
                    : t("命中订舱", "Matching bookings")
                  : t("业务来源", "Source records")}{" "}
                · {proof.records.length} / {report.matched ?? report.sample}
              </>
            ) : (
              <>
                {t("单据与节点", "Documents and milestones")} · {proof.records.length}
              </>
            )}
          </summary>
          {lines(proof.records)}
        </details>
      )}
      {proof.notes.map((s, i) => (
        <p className={proof.changed && !i ? "change-note" : ""} key={i}>
          {s}
        </p>
      ))}
      <p className="basis-at">
        {proof.office} · {proof.as_of.slice(0, 16).replace("T", " ")} · {proof.zone}
        {report && (
          <>
            {" "}
            · <code title={report.digest}>{report.digest.slice(0, 12)}</code>
          </>
        )}
      </p>
      <div className="basis-links">
        {active && proof.attention && (
          <Link className="btn ai" onClick={go} to={proof.attention.to}>
            {proof.attention.label}
            <ArrowUpRight size={14} />
          </Link>
        )}
        {proof.rfq?.priority && !proof.definitions?.length && (
          <Link className="btn" onClick={go} to={proof.rfq.priority.to}>
            <Files size={14} />
            {t("查看本人待跟进", "Open my follow-ups")} · {proof.rfq.priority.total}
          </Link>
        )}
        {proof.to &&
          !(proof.rfq?.priority && proof.definitions?.length) &&
          (!active || proof.attention?.to !== proof.to) && (
            <Link className="btn" onClick={go} to={proof.to}>
              <Files size={14} />
              {proof.to.startsWith("/rfqs")
                ? proof.to.startsWith("/rfqs/")
                  ? t("打开询价", "Open enquiry")
                  : t("查看全部匹配询价", "Open matching enquiries")
                : proof.to.startsWith("/analytics/branches")
                  ? t("打开分支对照", "Open comparison")
                  : report
                    ? t("打开报表", "Open report")
                    : t("打开原记录", "Open record")}
            </Link>
          )}
        {report?.matching && (
          <Link className="btn" onClick={go} to={report.matching}>
            {report.scope.report === "cases"
              ? t("查看命中工单", "View matching cases")
              : t("查看命中订舱", "View matches")}
            <ArrowUpRight size={14} />
          </Link>
        )}
        {active && proof.plan && <Prepare input={proof.plan} after={close} disabled={busy} />}
      </div>
    </section>
  )
}
