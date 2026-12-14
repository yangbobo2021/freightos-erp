// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLayoutEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"
import { ArrowRight, CalendarCheck2, ChartNoAxesCombined, Check, LoaderCircle, Ship } from "lucide-react"
import { useApp, useLang } from "../api"
import { stages, timestamp, type T } from "../labels"
import { Card } from "../panels"
import { Flag, useSubmit } from "../ui"
import { Citation, Warnings } from "./source"
import { clock, issue } from "./text"
import {
  path,
  type CallLine,
  type CallPlan,
  type Detail,
  type Sailing,
  type VesselEvidence,
} from "./types"

type Choice = {
  booking: number
  revision: number
  index: number
  more: boolean
  reporter: string
  evidence: string
}
type Check = { proposal: CallPlan; signature: string }
type Saved = Check & { request: Choice }
type Props = { item: Detail; info: VesselEvidence; done: () => void }

const title = (t: T, row: CallLine) =>
  row.stage === "departed" ? t("实际开航", "Actual departure") : t("实际到港", "Actual arrival")
function reason(t: T, code: string) {
  const mapping: Record<string, string> = {
    format: t(
      "需要单独一行的日期、时间和 UTC 偏移",
      "Use a separate line with a date, time and UTC offset",
    ),
    future: t("时刻仍在未来，请核对实际回执", "The event is in the future. Check the actual receipt"),
    conflict: t(
      "同一事件有不同读法，需重新核实原件",
      "Conflicting readings for this event. Verify the original",
    ),
    port: t("地点与本批起讫港不符", "The port differs from the booking"),
    sequence: t("请先核实前序节点", "Check preceding milestones first"),
    exists: t("这项实船回执已登记", "Already recorded on this booking"),
    review: t(
      "来件含待核实的表述或未读内容，请取得明确回执。",
      "Uncertain or unread content. Obtain a clear confirmation.",
    ),
    identifier: t(
      "缺少主提单号或订舱号，请核对原件。",
      "Check the original for a master B/L or booking reference.",
    ),
    references: t(
      "来件编号或航次不一致，请核对原件。",
      "The references or voyage conflict. Check the original.",
    ),
    ambiguous: t(
      "找到多份订舱，请向承运人核实唯一编号。",
      "Multiple bookings match. Confirm a unique reference with the carrier.",
    ),
    unmatched: t(
      "无法匹配已确认的水运订舱，请核对编号和船名航次。",
      "No matching confirmed booking. Check the reference, vessel and voyage.",
    ),
  }
  return mapping[code] || issue(t, code)
}

function SailingRef({ booking: b }: { booking: Sailing }) {
  return (
    <div className="chg-sailing">
      <div className="chg-route">
        <strong>
          <Ship size={17} aria-hidden />
          {b.vessel} · {b.voyage}
        </strong>
        <Link className="link" to={b.path}>
          {b.number}
          <ArrowRight size={14} aria-hidden />
        </Link>
      </div>
      <div>
        {b.origin} → {b.destination}　·　{b.carrier}
      </div>
      <small>{[b.mbl, b.reference].filter(Boolean).join("　·　")}</small>
    </div>
  )
}

function Reading({
  row,
  booking: b,
  selected = false,
  pick,
}: {
  row: CallLine
  booking?: Sailing | null
  selected?: boolean
  pick?: () => void
}) {
  const { t } = useLang()
  const dep = row.stage === "departed"
  const location = row.port || (b && (dep ? b.origin : b.destination))
  const scheduled = b && (dep ? b.etd : b.eta)
  const identity = title(t, row) + " · " + (location || "—")
  return (
    <div className={"chg-reading" + (selected ? " chosen" : "")}>
      <div className="chg-route">
        {pick ? (
          <label className="check">
            <input type="radio" name="event" checked={selected} onChange={pick} required />
            <strong>{identity}</strong>
          </label>
        ) : (
          <b>{identity}</b>
        )}
        <Citation part={row.section} line={row.line} />
      </div>
      <div className="chg-quote">{row.quote}</div>
      {row.local && (
        <div className="chg-last">
          <b>{clock(row.local)}</b>
          {scheduled && (
            <small>
              {dep ? "ETD" : "ETA"}　{scheduled}
            </small>
          )}
        </div>
      )}
      {row.problem && (
        <span className={row.problem === "exists" ? "" : "chg-risk"}>{reason(t, row.problem)}</span>
      )}
    </div>
  )
}

function Effects({ plan, past = false }: { plan: CallPlan; past?: boolean }) {
  const { t } = useLang()
  const changed = plan.jobs.filter((j) => j.change).length
  return (
    <div className="chg-stack">
      <SailingRef booking={plan.booking} />
      <div>
        <Reading row={plan.line} booking={plan.booking} />
        <small>
          {plan.zone} · {plan.source} · {plan.evidence}
        </small>
      </div>
      <div className="chg-impact">
        <span>
          <b>{changed}</b>
          {past ? t("已登记单票", "Jobs updated") : t("拟登记单票", "Jobs to update")}
        </span>
        <span>
          <b>{plan.jobs.length - changed}</b>
          {t("保留原记录", "Kept unchanged")}
        </span>
        {plan.line.stage === "arrived" && (
          <span>
            <b>{plan.units.length}</b>
            {t("卸船跟进", "Discharge tasks")}
          </span>
        )}
      </div>
      {!changed && (
        <Flag>
          {t(
            "只补实船回执，单票进度和原始凭据保持不变。",
            "Evidence only. Existing shipment stages and receipts stay unchanged.",
          )}
        </Flag>
      )}
      <div>
        {plan.jobs.map((j) => (
          <div className="chg-house" key={j.id}>
            <div>
              <Link className="link" to={j.path}>
                {j.number}
              </Link>
              　{j.house}
              <small>{j.customer}</small>
            </div>
            <div>
              {stages[j.stage] ? t(...stages[j.stage]) : j.stage}
              {j.change ? " → " + title(t, plan.line) : " · " + t("已有同日节点", "Same day on file")}
            </div>
          </div>
        ))}
      </div>
      {!!plan.units.length && (
        <div className="chg-links">
          {t("核对卸船回执", "Check discharge receipts")}
          {plan.units.map((u) => (
            <Link className="link" to={u.path} key={u.path}>
              {u.code}
            </Link>
          ))}
        </div>
      )}
    </div>
  )
}

function Approval({
  item,
  review,
  back,
  done,
}: {
  item: Detail
  review: Saved
  back: () => void
  done: () => void
}) {
  const { api, notice, refresh } = useApp(),
    { t } = useLang()
  const [verified, verify] = useState(false)
  const submit = useSubmit(async (_, key) => {
    await api(path(item.id) + "/confirm-call", {
      key,
      version: item.version,
      data: { ...review.request, signature: review.signature, checked: verified },
    })
    notice(t("实船回执已登记，船期计划保持不变", "Vessel event recorded. Planned dates are unchanged."))
    done()
    refresh()
  })
  return (
    <Card title={t("核实实船回执的影响", "Review vessel event")}>
      <div className="chg-stack">
        <Effects plan={review.proposal} />
        {review.proposal.line.stage === "arrived" && (
          <Flag>
            {t(
              "到港后仍需分别核对卸船、清关和放货。",
              "Check discharge, customs clearance and cargo release separately.",
            )}
          </Flag>
        )}
        <form className="chg-stack chg-confirm" onSubmit={submit.run}>
          <p>
            {review.request.more
              ? t("本次登记后，原件留在待核对列表。", "Keep this notice open after posting.")
              : t("本次登记后，将来件标为已办理。", "Mark this notice as posted after confirmation.")}
          </p>
          <label className="check">
            <input
              type="checkbox"
              required
              checked={verified}
              onChange={(e) => verify(e.target.checked)}
            />
            {t(
              "已核实原件、船名航次、港口、实际时刻和每票的处理结果。",
              "I verified the original, vessel, voyage, port, actual time and each shipment outcome.",
            )}
          </label>
          {submit.error && <Flag danger>{submit.error}</Flag>}
          <div className="actions">
            <button type="button" className="btn" onClick={back} disabled={submit.busy}>
              {t("返回核对", "Back to review")}
            </button>
            <button type="submit" className="btn primary" disabled={submit.busy || !verified}>
              {submit.busy ? <LoaderCircle size={16} className="spin" /> : <Check size={16} />}
              {t("登记实船回执", "Post vessel event")}
            </button>
          </div>
        </form>
      </div>
    </Card>
  )
}

export function CallReview({ item, info, done }: Props) {
  const { t } = useLang(),
    { api } = useApp()
  const { rows, booking, problem, zone } = info
  const ready = rows.filter((r) => !r.problem)
  const [index, pick] = useState(ready.length === 1 ? ready[0].index : -1)
  const [reporter, party] = useState("")
  const [evidence, cite] = useState("")
  const [more, keep] = useState(
    new Set(rows.filter((r) => r.problem !== "exists").map((r) => r.stage)).size > 1,
  )
  const [review, show] = useState<Saved>()
  const anchor = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (review && anchor.current) {
      anchor.current.focus({ preventScroll: true })
      anchor.current.scrollIntoView({ block: "start" })
    }
  }, [review])
  const check = useSubmit(async (_, key) => {
    if (!booking || index < 0) return
    const request = { booking: booking.id, revision: booking.version, index, reporter, evidence, more }
    const data = await api<Check>(path(item.id) + "/check-call", {
      key,
      version: item.version,
      data: request,
    })
    show({ ...data, request })
  })
  return (
    <div className="chg-anchor chg-call" ref={anchor} tabIndex={-1}>
      {review ? (
        <Approval item={item} review={review} done={done} back={() => show(undefined)} />
      ) : (
        <Card title={t("核对实船回执", "Verify vessel events")}>
          <form className="chg-stack" onSubmit={check.run}>
            {booking && <SailingRef booking={booking} />}
            {problem && <Flag danger>{reason(t, problem)}</Flag>}
            <Warnings flags={item.facts.warnings} />
            <div className="chg-lines">
              <small>
                {t("原文与机构当地时刻", "Original and office time")} · {zone}
              </small>
              {rows.map((r) => (
                <Reading
                  row={r}
                  booking={booking}
                  key={r.index}
                  selected={index === r.index && !!booking}
                  pick={!r.problem && booking ? () => pick(r.index) : undefined}
                />
              ))}
            </div>
            {!!ready.length && booking && (
              <>
                <label>
                  {t("回执来源", "Reporting party")}
                  <input
                    maxLength={150}
                    placeholder={t(
                      "实际出具回执的承运人、港口或代理",
                      "Carrier, port or agent that issued this receipt",
                    )}
                    value={reporter}
                    onChange={(e) => party(e.target.value)}
                    required
                  />
                </label>
                <label>
                  {t("核对依据", "Review reference")}
                  <input
                    maxLength={300}
                    placeholder={t("回执编号或复核记录", "Receipt number or review log")}
                    value={evidence}
                    onChange={(e) => cite(e.target.value)}
                    required
                  />
                </label>
                <label className="check">
                  <input type="checkbox" checked={more} onChange={(e) => keep(e.target.checked)} />
                  {t("保留来件，继续核对其他事项", "Keep open for further review")}
                </label>
                {check.error && <Flag danger>{check.error}</Flag>}
                <div className="actions">
                  <button
                    className="btn primary"
                    disabled={check.busy || index < 0 || !reporter.trim() || !evidence.trim()}
                  >
                    {check.busy ? <LoaderCircle size={16} className="spin" /> : <ArrowRight size={16} />}
                    {t("预览受影响单票", "Preview affected shipments")}
                  </button>
                </div>
              </>
            )}
          </form>
        </Card>
      )}
    </div>
  )
}

export function CallHistory({ item }: { item: Detail }) {
  const { t } = useLang()
  return (
    <Card title={t("已登记的实船回执", "Posted vessel events")}>
      <div className="chg-stack chg-call">
        {item.calls.map((event) => (
          <article key={event.id} className="chg-receipt">
            <div className="chg-route">
              <strong>
                <CalendarCheck2 size={16} aria-hidden />
                {title(t, event.plan.line)}
              </strong>
              <span>
                {event.actor} · {timestamp(event.at)}
              </span>
            </div>
            <Effects plan={event.plan} past />
            {event.tasks.map((task) => (
              <div className="chg-route" key={task.id}>
                <Link className="link" to={task.path}>
                  {task.number} · {t("卸船跟进", "Discharge follow-up")}
                </Link>
                <span>
                  {task.done
                    ? t("已完成", "Completed") + " · " + timestamp(task.done)
                    : t("待核对", "Open") + " · " + task.due}
                </span>
              </div>
            ))}
            <Link className="link" to={event.analysis}>
              <ChartNoAxesCombined size={15} aria-hidden />
              {t("查看船期表现", "View schedule reliability")}
            </Link>
          </article>
        ))}
      </div>
    </Card>
  )
}
