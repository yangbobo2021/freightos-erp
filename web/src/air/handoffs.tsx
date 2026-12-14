// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight, Check, Circle, RefreshCw, AlertCircle, PlaneTakeoff } from "lucide-react"
import { Link } from "react-router-dom"
import { useLang, useQuery } from "../api"
import { timestamp, type T } from "../labels"
import { directions, nameOf, type Vocabulary } from "../movement"
import type { Job } from "../types"
import { Load } from "../ui"
import "./handoffs.css"

type Amount = { pieces: number; weight: string; volume: string }
type Ref = { id: number; number: string }
type Leg = {
  hop: number
  sequence: number
  flight: number
  code: string
  carrier: string
  origin: string
  destination: string
  scheduled: [string, string]
  final: boolean
  partner: boolean
  status: string
  accepted: string | null
  acceptance: string
  depart: string | null
  lift: string
  arrive: string | null
  receipt: string
  resolution: string
  packing: (Amount & {
    receipt: string
    unit: { id: number; code: string; seal: string; state: string; returned: string } | null
  })[]
  station: null | (Amount & { agent: string; reference: string })
  tally: { expected: number; pieces: number; affected: number; condition: string } | null
}
type Issue = Ref & {
  kind: string
  state: string
  pending: boolean
  pieces: number
  recovered: number
  outstanding: number
  lost: number
  report: string
  resolution: string
  occurred: string
  hop: number
  flight: string
  booking: number
  recovery: Ref | null
  history: {
    at: string
    actor: string
    pieces: number
    action: string
    evidence: string
    reply: string
  }[]
  task: Ref & { owner: string; due: string; completed: string | null }
}
type Manifest = Amount & {
  shipment: number
  number: string
  direction: string
  file: number
  reference: string
  mawb: string
  house: number
  label: string
  direct: boolean
  checked_at: string
  zone: string
  review: string
  reviewed: string | null
  breakdown: string | null
  evidence: string
  released: string | null
  recipient: string
  receipt: string
  undelivered: boolean
  batches: (Ref & Amount & { state: string; review: boolean; confirmation: string; sectors: Leg[] })[]
  issues: Issue[]
  totals: {
    assigned: number
    untallied: number
    received: number | null
    recovered: number
    lost: number
    missing: number
    recorded: number | null
    open: number
  }
}
const kind: Vocabulary = {
  offload: ["短装", "Short shipment"],
  short: ["少到", "Short landing"],
  damage: ["货损", "Damage"],
  irregular: ["交接异常", "Irregularity"],
  extra: ["多到", "Overage"],
}
const disposition: Vocabulary = {
  claim: ["已核准未补回", "Confirmed shortfall"],
  open: ["待处理", "Open"],
  closed: ["已处理", "Resolved"],
  abandoned: ["已撤销", "Cancelled"],
}
const historyLabel: Vocabulary = {
  recover: ["实际补到", "Recovered"],
  resolve: ["核实处理", "Reconciled"],
  propose: ["提交未补回", "Report shortfall"],
  return: ["退回", "Returned"],
  withdraw: ["撤回", "Withdrawn"],
  approve: ["核准未补回", "Confirm shortfall"],
}
const time = (at: string | null) => (at ? timestamp(at) : "")
const size = (t: T, m: Amount) =>
  m.pieces + " " + t("件", "pcs") + " · " + m.weight + " kg · " + m.volume + " m³"

function Event({
  what,
  when,
  proof,
  done,
}: {
  what: string
  when?: string | null
  proof: string
  done: boolean
}) {
  return (
    <li className={done ? "verified" : ""}>
      {done ? <Check size={14} /> : <Circle size={11} />}
      <span>{what}</span>
      <div>
        {when && <time>{time(when)}</time>}
        {proof && <p>{proof}</p>}
      </div>
    </li>
  )
}

function Sector({ leg }: { leg: Leg }) {
  const { t } = useLang()
  const tally = leg.tally,
    station = leg.station
  return (
    <div className="at-sector">
      <div className="at-flight">
        <PlaneTakeoff size={15} />
        <Link className="link" to={"/work/flights/" + leg.flight}>
          {leg.code}
        </Link>
        <b>
          {leg.origin.slice(-3)} → {leg.destination.slice(-3)}
        </b>
        <span>{leg.carrier}</span>
        {leg.partner && <span>{t("代理订舱", "Agent booking")}</span>}
        {leg.status === "cancelled" && <strong>{t("已停航", "Cancelled")}</strong>}
      </div>
      <p>
        {t("计划（机场当地时间）", "Schedule (airport local)")} · {leg.scheduled.join(" → ")}
      </p>
      {leg.packing.map((p, i) => (
        <div className="at-pack" key={i}>
          {p.unit ? (
            <Link className="link" to={"/work/air-units/" + p.unit.id}>
              {p.unit.code}
            </Link>
          ) : (
            <b>{t("散装", "Loose")}</b>
          )}
          <span>{size(t, p)}</span>
          <span>{p.receipt}</span>
          {p.unit?.seal && (
            <span>
              {t("封签", "Seal")} {p.unit.seal}
            </span>
          )}
          {p.unit?.returned && (
            <span>
              {t("交还", "Returned")} · {p.unit.returned}
            </span>
          )}
        </div>
      ))}
      {station && (
        <div className="at-pack">
          <b>{t("外包地勤", "Handler")}</b>
          <span>{station.agent}</span>
          <span>{size(t, station)}</span>
        </div>
      )}
      {tally && (
        <div className={"at-tally" + (tally.expected !== tally.pieces || tally.affected ? " warn" : "")}>
          {leg.final ? t("目的站", "Destination") : t("中转站", "Transit")} · {t("应到", "Expected")}{" "}
          {tally.expected} · {t("实到", "Received")} {tally.pieces}
          {tally.affected > 0 && (
            <>
              {" "}
              · {nameOf(t, kind, tally.condition)} {tally.affected}
            </>
          )}
        </div>
      )}
      <ol className="at-events">
        <Event
          what={t("收运", "Accepted")}
          when={leg.accepted}
          proof={leg.acceptance}
          done={!!leg.accepted}
        />
        <Event what={t("起飞", "Uplift")} when={leg.depart} proof={leg.lift} done={!!leg.depart} />
        <Event what={t("理货", "Tallied")} when={leg.arrive} proof={leg.receipt} done={!!tally} />
        <Event what={t("交接", "Handover")} proof={leg.resolution} done={!!leg.resolution} />
      </ol>
    </div>
  )
}

function Exception({ i }: { i: Issue }) {
  const { t } = useLang()
  return (
    <article className={"at-issue" + (i.state === "open" ? " pending" : "")}>
      <div>
        <AlertCircle size={15} />
        <b>
          {nameOf(t, kind, i.kind)} · {i.pieces} {t("件", "pcs")}
        </b>
        <Link className="link" to={"/work/air-incidents/" + i.id}>
          {i.number}
          <ArrowUpRight size={13} />
        </Link>
        <strong>
          {i.pending ? t("待复核未补回", "Shortfall in review") : nameOf(t, disposition, i.state)}
        </strong>
      </div>
      <p>
        {i.flight} · {time(i.occurred)} · {i.report}
      </p>
      <p>
        {i.kind === "short" ? t("实补", "Recovered") : t("已处理", "Resolved")} {i.recovered} ·{" "}
        {t("待处理", "Open")} {i.outstanding}
        {i.lost > 0 && (
          <>
            {" "}
            · {t("未补回", "Unrecovered")} {i.lost}
          </>
        )}
        {i.resolution && " · " + i.resolution}
      </p>
      {i.recovery && (
        <p>
          {t("关联补运", "Rebooked on")}{" "}
          <Link className="link" to={"/work/air-bookings/" + i.recovery.id}>
            {i.recovery.number}
          </Link>
        </p>
      )}
      <p>
        <Link className="link" to={"/tasks/" + i.task.id}>
          {i.task.number}
        </Link>{" "}
        {i.task.owner
          ? " · " + i.task.owner
          : i.task.completed
            ? ""
            : " · " +
              (i.pending ? t("待主管复核", "Awaiting reviewer") : t("待分派", "Unassigned"))}{" "}
        ·{" "}
        {i.task.completed
          ? t("已办结", "Completed") + " " + time(i.task.completed)
          : t("截止", "Due") + " " + i.task.due}
      </p>
      {!!i.history.length && (
        <details>
          <summary>
            {t("处理记录", "Action history")} · {i.history.length}
          </summary>
          <ol>
            {i.history.map((r, index) => (
              <li key={index}>
                <b>
                  {nameOf(t, historyLabel, r.action)} · {r.pieces} {t("件", "pcs")}
                </b>{" "}
                <span>
                  {time(r.at)} · {r.actor}
                </span>
                <p>{[r.reply, r.evidence].filter(Boolean).join(" · ")}</p>
              </li>
            ))}
          </ol>
        </details>
      )}
    </article>
  )
}

export default function Handoffs({ job }: { job: Job }) {
  const { t } = useLang()
  const q = useQuery<Manifest>("shipments/" + job.id + "/air-trace")
  const m = q.data
  if (!m || q.loading) return <Load error={q.error} retry={q.retry} />
  const a = m.totals
  const stats: [string, number | null][] = [
    [t("原委托", "Booked"), m.pieces],
    [t("首报实到", "Initial tallies"), a.received],
    [t("实际补到", "Recovered"), a.recovered],
    [t("少到待处理", "Missing"), a.missing],
    [t("核准未补回", "Confirmed shortfall"), a.lost],
    [t("待理货", "Untallied"), a.untallied],
  ]
  return (
    <div className="modal-body air-trace">
      <div className="at-title">
        <div>
          <p>
            {m.number} · {nameOf(t, directions, m.direction)} · {m.direct ? t("直单", "Direct") : "HAWB"}
          </p>
          <h3>{m.label}</h3>
          <Link className="link" to={"/work/air-files/" + m.file}>
            MAWB {m.mawb}
            <ArrowUpRight size={14} />
          </Link>
        </div>
        <button type="button" onClick={q.retry} className="btn tiny">
          <RefreshCw size={14} />
          {t("刷新凭据", "Refresh")}
        </button>
      </div>
      <div className="at-summary">
        <div>
          <span>{t("目的站累计实到", "Recorded at destination")}</span>
          <b>
            {a.recorded ?? "—"} <small>{t("件", "pcs")}</small>
          </b>
        </div>
        <dl>
          {stats.map(([key, value]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{value ?? "—"}</dd>
            </div>
          ))}
        </dl>
      </div>
      <p>
        {t(
          "各批末段首次理货加实际补到，未理货显示横线。中转不重复计入。",
          "Initial destination tallies plus recovered pieces. A dash means no tally yet. Transit is excluded.",
        )}
      </p>
      {(m.undelivered || a.open > 0 || a.untallied > 0 || m.pieces > a.assigned) && (
        <div className="at-warning" role="status">
          {[
            m.undelivered && t("未交付结案，未放货", "Closed without delivery or release"),
            a.open > 0 && t("未结异常", "Open issues") + " " + a.open,
            a.untallied > 0 &&
              t("尚待理货", "Awaiting tally") + " " + a.untallied + " " + t("件", "pcs"),
            m.pieces > a.assigned &&
              t("待分配", "Unassigned") + " " + (m.pieces - a.assigned) + " " + t("件", "pcs"),
          ]
            .filter(Boolean)
            .join(" · ")}
        </div>
      )}
      {m.issues.length > 0 && (
        <section>
          <h4>{t("差异与跟进", "Discrepancies & follow-up")}</h4>
          {m.issues.map((i) => (
            <Exception key={i.id} i={i} />
          ))}
        </section>
      )}
      <section>
        <h4>
          {t("订舱与航段", "Bookings & sectors")}{" "}
          <span>
            {m.batches.length} {t("批", "batches")}
          </span>
        </h4>
        <p>
          {t("实际事件时间", "Actual times")} · {m.zone}
        </p>
        {m.batches.map((b) => (
          <article className="at-booking" key={b.id}>
            <div>
              <Link className="link" to={"/work/air-bookings/" + b.id}>
                {b.number}
                <ArrowUpRight size={13} />
              </Link>
              <b>{size(t, b)}</b>
              {b.review && <strong>{t("变更待核", "Check changes")}</strong>}
              <p>{b.confirmation || t("等待确认回执", "Awaiting confirmation")}</p>
            </div>
            {b.sectors.map((f) => (
              <Sector key={f.hop} leg={f} />
            ))}
          </article>
        ))}
      </section>
      <section>
        <h4>{t("运单核对与放货", "Waybill & release")}</h4>
        <ol className="at-events">
          <Event what={t("复核", "Reviewed")} when={m.reviewed} proof={m.review} done={!!m.reviewed} />
          <Event
            what={t("拆单", "Breakdown")}
            when={m.breakdown}
            proof={m.evidence}
            done={!!m.breakdown}
          />
          <Event
            what={t("放货", "Release")}
            when={m.released}
            proof={
              m.undelivered
                ? t("未交付结案", "Closed without delivery")
                : [m.recipient, m.receipt].filter(Boolean).join(" · ")
            }
            done={!!m.released}
          />
        </ol>
      </section>
      <p>
        {t("核对时间", "Checked")} · {time(m.checked_at)} · {m.zone}
      </p>
    </div>
  )
}
