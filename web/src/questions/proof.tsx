// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight, CornerDownRight, Files, ListTree } from "lucide-react"
import { Link } from "react-router-dom"
import { useApp, useLang } from "../api"
import type { Prompt } from "../decisions"
import { Prepare } from "../studio"
import "./proof.css"

type Evidence = {
  label: string
  value: string
  note: string
  to?: string
  ask?: string
  prior?: string
}

export interface Proof {
  title: string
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

export function EvidencePanel({
  proof,
  active,
  busy,
  ask,
  close,
}: {
  proof: Proof
  active: boolean
  busy: boolean
  ask: (text: string) => void
  close: () => void
}) {
  const { t } = useLang()
  const { refresh } = useApp()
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
        {proof.to && (!active || proof.attention?.to !== proof.to) && (
          <Link className="btn" onClick={go} to={proof.to}>
            <Files size={14} />
            {proof.to.startsWith("/analytics/branches")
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
