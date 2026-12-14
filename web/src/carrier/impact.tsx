// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { CheckCircle2, CircleDashed, ArrowRight, ArrowUpRight, CircleAlert } from "lucide-react"
import { useLang } from "../api"
import { timestamp, type T } from "../labels"
import { Card } from "../panels"
import { Status, Flag } from "../ui"
import { Citation, Warnings } from "./source"
import { field, clock } from "./text"
import type { Booking, Detail, Job, Plan } from "./types"

function Movement({ booking: b, cancel }: { booking: Booking; cancel: boolean }) {
  const { t } = useLang()
  return (
    <article className="chg-movement">
      <div className="chg-route">
        <Link className="link" to={"/work/air-bookings/" + b.id}>
          {b.number}
          <ArrowUpRight size={14} />
        </Link>
        <b className={b.rebook ? "chg-risk" : "muted"}>
          {b.rebook ? t("需改配", "Rebook") : t("需核对", "Review")}
        </b>
      </div>
      <small>
        <Link to={"/work/air-files/" + b.file}>MAWB {b.master}</Link> · {b.pieces} {t("件", "pcs")} ·{" "}
        {b.weight} kg · {b.volume} m³
      </small>
      <ol>
        {b.legs.map((l) => (
          <li key={l.hop} className={l.changed ? "changed" : ""}>
            <b>
              {l.code} · {l.origin.slice(-3)} → {l.destination.slice(-3)}
            </b>
            {l.partner && <span> · {t("联运", "Interline")}</span>}
            {cancel && l.changed ? (
              <span className="chg-risk"> · {t("停航", "Cancelled")}</span>
            ) : (
              <>
                <div>
                  {l.departed ? t("实际起飞", "Departed") : t("预计起飞", "ETD")} {clock(l.depart)}
                  <br />
                  {l.arrived ? t("实际抵达", "Arrived") : t("预计抵达", "ETA")} {clock(l.arrive)}
                </div>
                {!l.departed && !l.partner && (
                  <small>
                    {t("交货截止", "Cut-off")} {clock(l.cutoff)}
                  </small>
                )}
              </>
            )}
          </li>
        ))}
      </ol>
      {b.connections.map((c, i) => (
        <div key={i} className={"chg-connection" + (c.too_short || c.cutoff_missed ? " chg-risk" : "")}>
          <b>
            {c.station.slice(-3)} · {c.incoming} → {c.outgoing}
          </b>
          <div>
            {t("可衔接时间", "Available from")} {clock(c.available)}
          </div>
          <div>
            {t(
              "转机 " + c.minutes + " 分钟，最低 " + c.required + " 分钟",
              "Transfer " + c.minutes + " min, minimum " + c.required + " min",
            )}
            {c.too_short &&
              " · " +
                t("少 " + (c.required - c.minutes) + " 分钟", c.required - c.minutes + " min short")}
            {c.cutoff_missed && " · " + t("已错过截止", "Cut-off missed")}
          </div>
        </div>
      ))}
    </article>
  )
}

function correspondence(t: T, key: string) {
  return (
    (
      {
        review: t("待复核", "In review"),
        change: t("待重拟", "Redraft"),
        ready: t("已核准", "Approved"),
        sent: t("等待回执", "Awaiting reply"),
        complete: t("已发出", "Sent"),
        confirmed: t("已收妥", "Acknowledged"),
        superseded: t("已替代", "Replaced"),
      } as Record<string, string>
    )[key] || key
  )
}
function Shipment({ job: j }: { job: Job }) {
  const { t } = useLang()
  return (
    <article className="chg-job">
      <div className="chg-route">
        <Link className="link" to={"/shipments/" + j.id}>
          {j.number}
          <ArrowUpRight size={14} />
        </Link>
        <Status value={j.stage} stage />
      </div>
      <div>
        <b>{j.customer}</b> · {t("交由", "Assigned to")} {j.assignee}
      </div>
      {j.pieces != null && (
        <small>
          {j.house} · {j.pieces} {t("件", "pcs")} · {j.weight} kg · {j.volume} m³
        </small>
      )}
      {j.office_zone && (j.delivery_by || j.ready_on) && (
        <small>
          {t("业务日", "Office dates")} · {j.office_zone}
          {j.ready_on &&
            j.cutoff_day &&
            " · " +
              t("首段截止 ", "First cut-off ") +
              j.cutoff_day +
              " · " +
              t("备妥 ", "Ready ") +
              j.ready_on}
          {j.last_arrival && " · " + t("末段抵达 ", "Final arrival ") + j.last_arrival}
        </small>
      )}
      {j.ready && (
        <p className="chg-risk">
          <CircleAlert size={14} />
          {t("备货晚于截止日", "Ready after cut-off")} · {j.ready}
        </p>
      )}
      {j.deadline ? (
        <p className="chg-risk">
          <CircleAlert size={14} />
          {t("预计晚于客户交期", "Expected after customer deadline")} · {j.deadline}
        </p>
      ) : (
        j.delivery_by && (
          <p>
            {t("客户交期", "Due to customer")} · {j.delivery_by}
            {!j.last_arrival && " · " + t("待改配后重算", "Recheck after rebooking")}
          </p>
        )
      )}
      {!!j.notices.length && (
        <div className="chg-correspondence">
          <b>{t("需复查的通知", "Revisit notices")}</b>
          {j.notices.map((n) => (
            <Link key={n.id} to={"/work/dispatch-notices/" + n.id}>
              {n.number} · {n.audience === "customer" ? t("客户", "Customer") : t("代理", "Agent")} ·{" "}
              {correspondence(t, n.state)}
              <ArrowUpRight size={12} />
            </Link>
          ))}
        </div>
      )}
    </article>
  )
}
export function Impact({ plan: p, history = false }: { plan: Plan; history?: boolean }) {
  const { t } = useLang()
  const { jobs, bookings, affected, replaces, task_count } = p.effect
  const cancelled = p.operation === "cancel"
  const distinct = new Set(jobs.map((j) => j.id))
  const changed = p.decisions.filter((d) => d.method !== "keep")
  const kept = p.decisions.filter((d) => d.method === "keep")
  return (
    <div className="chg-stack">
      <div className="chg-receipt">
        <div className="chg-route">
          <strong>{p.target.service}</strong>
          <Link className="link" to={p.target.to}>
            {p.target.number}
            <ArrowUpRight size={14} />
          </Link>
        </div>
        {cancelled && (
          <div className="chg-risk">
            {t("航班停航", "Flight cancellation")} · {clock(p.target.plan.depart)}
          </div>
        )}
        {changed.map((d) => (
          <div key={d.key} className="chg-swap">
            <span>{field(t, d.key)}</span>
            <span>
              <span>{clock(d.before)}</span> <ArrowRight size={13} /> <b>{clock(d.after)}</b>
            </span>
            {d.source ? (
              <Citation part={d.source.section} line={d.source.line} />
            ) : (
              <small>
                {t("人工值", "Entered")} · {d.input}
              </small>
            )}
          </div>
        ))}
        {!!kept.length && (
          <details>
            <summary>
              {t("保留现值", "Kept")} · {kept.map((d) => field(t, d.key)).join(" / ")}
            </summary>
            {kept.map((d) => (
              <p key={d.key}>
                {field(t, d.key)} · {clock(d.before)}
              </p>
            ))}
          </details>
        )}
      </div>
      <div className="chg-facts">
        <p>
          <b>{t("依据", "Evidence")}</b> · {p.evidence}
        </p>
        {p.reason && (
          <p>
            <b>{t("说明", "Notes")}</b> · {p.reason}
          </p>
        )}
      </div>
      {history && <Warnings flags={p.warnings} />}
      <div className="chg-impact">
        <span>
          <b>{distinct.size}</b>
          {t("受影响单票", "Shipments")}
        </span>
        {bookings && (
          <span>
            <b>{bookings.length}</b>
            {t("订舱", "Bookings")}
          </span>
        )}
        <span>
          <b>{task_count}</b>
          {t("单票跟进", "Job follow-ups")}
        </span>
      </div>
      {affected && (
        <>
          {affected.booking && (
            <Link className="link" to={"/work/ocean-bookings/" + affected.booking.id}>
              {t("海运订舱", "Ocean booking")} · {affected.booking.number}
              <ArrowUpRight size={14} />
            </Link>
          )}
          {!!affected.papers.length && (
            <div className="chg-stack">
              <b>{t("需核实的海运单证", "Ocean documents to check")}</b>
              {affected.papers.map((b) => (
                <Link className="link" key={b.id} to={"/work/ocean-bills/" + b.id}>
                  {b.number}
                  <ArrowUpRight size={14} />
                </Link>
              ))}
            </div>
          )}
          {!!affected.reports && (
            <Flag>
              {t("另需申报岗位复核的舱单", "Filings for separate review")} · {affected.reports}
            </Flag>
          )}
          {!!replaces?.length && (
            <small>
              {t("将替代的原跟进", "Prior follow-ups replaced")} ·{" "}
              {replaces.map((r) => r.number).join(" / ")}
            </small>
          )}
        </>
      )}
      {bookings?.map((b) => (
        <div className="chg-group" key={b.id}>
          <Movement booking={b} cancel={cancelled} />
          {jobs
            .filter((j) => j.booking === b.id)
            .map((j) => (
              <Shipment key={j.load} job={j} />
            ))}
        </div>
      ))}
      {!bookings && jobs.map((j) => <Shipment key={j.id} job={j} />)}
      {!jobs.length && (
        <small>
          {t("班次没有关联的有效订舱，仅更新航班。", "No active bookings. Only the flight will change.")}
        </small>
      )}
    </div>
  )
}

export function Actions({ item }: { item: Detail }) {
  const { t } = useLang()
  return (
    <Card title={t("已办理的班次", "Posted services") + " · " + item.actions.length}>
      <div className="chg-stack">
        {item.actions.map((a) => (
          <div className="chg-result" key={a.id}>
            <div className="chg-route">
              <strong>
                <CheckCircle2 size={18} /> {a.proposal.target.service}
              </strong>
              <Link className="link" to={a.proposal.target.to}>
                {a.proposal.target.number}
                <ArrowUpRight size={14} />
              </Link>
            </div>
            <small>
              {timestamp(a.at)} · {a.actor} · v{a.result.version}
            </small>
            {item.mode === "air" && a.result.tasks.some((n) => !n.completed_at && !n.missing) && (
              <div className="actions" style={{ marginTop: 10 }}>
                <Link to={"/flight-recovery/" + a.proposal.target.id} className="btn tiny">
                  {t("核对联合改配", "Coordinate rebooking")}
                  <ArrowRight size={13} />
                </Link>
              </div>
            )}
            {a.result.tasks.map((n) => (
              <div className="chg-follow" key={n.id}>
                {n.completed_at ? <CheckCircle2 size={15} /> : <CircleDashed size={15} />}
                {n.missing ? (
                  <span>
                    {n.number} · {t("请复核原记录", "Check original")}
                  </span>
                ) : (
                  <Link className="link" to={n.to}>
                    {n.number} · {n.shipment}
                    <ArrowUpRight size={14} />
                  </Link>
                )}
                <small>
                  {n.completed_at
                    ? t("已结束 ", "Ended ") + timestamp(n.completed_at)
                    : t("待跟进", "Follow up")}
                </small>
              </div>
            ))}
            <details>
              <summary>{t("当时核对的内容和影响", "Reviewed changes and impact")}</summary>
              <Impact history plan={a.proposal} />
            </details>
          </div>
        ))}
      </div>
    </Card>
  )
}
