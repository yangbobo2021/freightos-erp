// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useLocation, useParams, useSearchParams } from "react-router-dom"
import {
  ArrowRight,
  CalendarClock,
  Check,
  CircleAlert,
  Clock,
  ListChecks,
  RefreshCw,
  Ship,
} from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { timestamp, type T } from "../labels"
import { Heading, Load, Pager } from "../ui"
import "./booking.css"

type Flag = "late" | "missed" | "soon" | "slow" | "correct" | "revision"
type Event = "accept" | "change" | "reject"
type Review = {
  number: string
  booking: number
  customer_ref: string
  source: string
  carrier: string
  origin: string
  destination: string
  cutoff: string | null
  etd: string
  vessel: string
  voyage: string
  state: "confirmed" | "change" | "requested" | "cancelling"
  partner: boolean
  wait: string | null
  slow: boolean | null
  enough: boolean
  minimum: number
  flags: Flag[]
  work: { id: number; number: string; owner: string; due: string; priority: string; source: string }[]
  submission: { kind: "book" | "amend" | "cancel"; at: string; revision: number } | null
  reference: {
    count: number
    accepted: number
    rejected: number
    amend: number
    median: string | null
    p90: string | null
    percent: string | null
  }
  day: string
  zone: string
  page: number
  limit: number
  signature: string
  start: string
  end: string
  samples: {
    booking: number
    number: string
    revision: number
    submitted: string
    answered: string
    reply: Event
    hours: string
  }[]
}

function status(p: Review, t: T) {
  return {
    confirmed: t("已确认", "Confirmed"),
    change: t("待补正", "Update required"),
    requested: t("待回执", "Awaiting reply"),
    cancelling: t("撤销待复", "Cancellation pending"),
  }[p.state]
}

function follow(p: Review, t: T) {
  if (p.flags.includes("revision"))
    return t(
      "核对货量、船期与上次提交的版本，取得更新凭据后再登记。",
      "Check cargo and sailing against the last version. Record the change once verified.",
    )
  if (p.flags.includes("correct"))
    return t(
      "按回执逐项补正，复核截点后登记新一版申请。",
      "Check each requested change and the cut-off before recording a new revision.",
    )
  if (p.flags.includes("late"))
    return t(
      "核实实际离港情况。仍未启运时，请确认最新船期并复核后续安排。",
      "Verify departure. If still pending, check the sailing schedule and downstream arrangements.",
    )
  if (p.state === "cancelling")
    return t(
      "核实对方是否同意撤销，收到正式回复后再释放舱位。",
      "Verify the cancellation reply before releasing space.",
    )
  if (p.submission)
    return t(
      "核对对方收到的申请版本和当前截点。在原订舱登记实际回执。",
      "Check the submitted revision and current cut-off. Record the actual reply on the booking.",
    )
  if (p.partner)
    return t(
      "按代理预报核对交接和开航凭据。未推算代理的申请时间。",
      "Verify the handover and departure against the agent’s advice. Request time is unknown.",
    )
  return t(
    "跟进装运安排和实际开航，按凭据登记进度。",
    "Follow up on loading and departure. Record progress against the actual evidence.",
  )
}

function FollowUp({ p }: { p: Review }) {
  const { t } = useLang()
  const labels: Record<Flag, string> = {
    late: t("已过预计离港日", "Past ETD"),
    missed: t("已过截点", "Past cut-off"),
    soon: p.cutoff ? t("临近截点", "Near cut-off") : t("临近预计离港日", "Near ETD"),
    slow: t("久候首次回执", "Slow first reply"),
    correct: t("需补正", "Update required"),
    revision: t("变更待核", "Review changes"),
  }
  const urgent = p.flags.length > 0
  const s = p.submission
  const request =
    s &&
    {
      book: t("首次申请", "Initial request"),
      amend: t("变更申请", "Amendment"),
      cancel: t("撤销申请", "Cancellation"),
    }[s.kind]
  return (
    <section className="card bk-follow">
      <div className="bk-route">
        <div className="bk-line">
          <Ship size={19} />
          <span>{p.origin}</span>
          <ArrowRight size={15} />
          <span>{p.destination}</span>
        </div>
        <p>
          {p.carrier} · {[p.vessel, p.voyage].filter(Boolean).join(" ")}
        </p>
        <dl>
          <div>
            <dt>{t("订舱方", "Booked by")}</dt>
            <dd>{p.partner ? t("代理", "Agent") : t("本公司", "Our desk")}</dd>
          </div>
          <div>
            <dt>{t("最新预计离港", "Latest ETD")}</dt>
            <dd>{p.etd}</dd>
          </div>
          <div>
            <dt>{t("截点", "Cut-off")}</dt>
            <dd>{p.cutoff || t("参照离港日", "Refer to ETD")}</dd>
          </div>
          {s && (
            <div>
              <dt>
                {request} · v{s.revision}
              </dt>
              <dd>{timestamp(s.at)}</dd>
            </div>
          )}
          {p.wait != null && (
            <div>
              <dt>{t("零时已等", "Wait at midnight")}</dt>
              <dd>{p.wait} h</dd>
            </div>
          )}
        </dl>
      </div>
      <div className="bk-next">
        <div className="bk-flags">
          <h2>
            {urgent ? <CircleAlert size={17} /> : <Check size={17} />}{" "}
            {urgent ? t("优先跟进", "Follow up first") : t("按计划跟进", "On track")}
          </h2>
          {p.flags.map((f) => (
            <span key={f}>{labels[f]}</span>
          ))}
        </div>
        <p>{follow(p, t)}</p>
        {s?.kind === "book" && p.enough && (
          <p className="bk-compare">
            <Clock size={14} />
            {t("零时等待", "Midnight wait")} {p.wait} h ·{" "}
            {p.slow ? t("超过", "above") : t("未超过", "within")} P90 · {p.reference.p90} h
          </p>
        )}
        <h3>
          <ListChecks size={16} />
          {t("已有待办", "Open tasks")} · {p.work.length}
        </h3>
        {p.work.map((w) => (
          <Link className="bk-work" key={w.id} to={"/tasks/" + w.id}>
            <strong>
              {w.source === "sea-change"
                ? t("复核变更", "Review changes")
                : t("核对回执", "Check reply")}{" "}
              · {w.number}
            </strong>
            <span>{w.owner || t("待分配", "Unassigned")}</span>
            <span className={w.due < p.day ? "negative" : ""}>
              <CalendarClock size={14} /> {w.due}
            </span>
            <ArrowRight size={15} />
          </Link>
        ))}
        <small>
          {t(
            "此处只读，不会另派待办或联系承运人。",
            "Viewing this page creates no tasks and sends no messages.",
          )}
        </small>
      </div>
    </section>
  )
}

function Reference({ p, go }: { p: Review; go: (n: number) => void }) {
  const { t } = useLang()
  const r = p.reference
  const responses: Record<Event, string> = {
    accept: t("接受", "Accepted"),
    change: t("补正", "Update required"),
    reject: t("拒绝", "Declined"),
  }
  return (
    <section className="card bk-compare-desk">
      <header className="card-header">
        <div>
          <h2>
            {t("同一承运人及航线", "Same carrier and lane")} · {r.count}{" "}
            {t("份首次回执", "first replies")}
          </h2>
          <small>
            {t("本机构", "This office")} · {p.start} — {p.end} ·{" "}
            {t("已排除本票", "Current booking excluded")}
          </small>
        </div>
      </header>
      {!r.count ? (
        <div className="bk-empty">
          {t(
            "期间内没有可比的已答复初次申请，无法判断历史接受率和久候情况。",
            "No comparable initial replies in this period. Acceptance and slow reply status are unavailable.",
          )}
        </div>
      ) : (
        <>
          <div className="bk-values">
            <div>
              <span>{t("首次接受率", "First-pass acceptance")}</span>
              <b>{r.percent}%</b>
              <div className="bk-share" aria-hidden="true">
                {[r.accepted, r.amend, r.rejected].map((n, i) => (
                  <i key={i} style={{ width: (100 * n) / r.count + "%" }} />
                ))}
              </div>
              <div className="bk-key">
                {(["accept", "change", "reject"] as Event[]).map((a, i) => (
                  <small key={a}>
                    {responses[a]} {[r.accepted, r.amend, r.rejected][i]}
                  </small>
                ))}
              </div>
            </div>
            <div>
              <span>{t("首复中位数", "Median first reply")}</span>
              <b>{r.median} h</b>
              <small>{t("按实际首次答复用时", "Actual first reply times")}</small>
            </div>
            <div>
              <span>{t("首复 P90", "First reply P90")}</span>
              <b>{r.p90 ? r.p90 + " h" : "—"}</b>
              <small>
                {p.enough
                  ? t("覆盖九成回执的时长", "Time covering 90% of replies")
                  : t(
                      "少于 " + p.minimum + " 份，不判断久候",
                      "Fewer than " + p.minimum + " replies. No slow-reply assessment.",
                    )}
              </small>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("原订舱", "Booking")}</th>
                  <th>{t("首次申请", "Initial request")}</th>
                  <th>{t("首次回复", "First reply")}</th>
                  <th>{t("回执", "Response")}</th>
                  <th className="numeric">{t("用时", "Time")} · h</th>
                </tr>
              </thead>
              <tbody>
                {p.samples.map((sample) => (
                  <tr key={sample.booking}>
                    <td>
                      <Link className="link" to={"/work/ocean-bookings/" + sample.booking}>
                        {sample.number}
                      </Link>{" "}
                      · v{sample.revision}
                    </td>
                    <td data-label={t("申请", "Filed")}>{timestamp(sample.submitted)}</td>
                    <td data-label={t("回复", "Replied")}>{timestamp(sample.answered)}</td>
                    <td>{responses[sample.reply]}</td>
                    <td className="numeric">{sample.hours}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {r.count > p.limit && <Pager total={r.count} limit={p.limit} page={p.page} onPage={go} />}
        </>
      )}
    </section>
  )
}

export default function BookingReview() {
  const { id } = useParams()
  const { workspace } = useApp()
  const { t } = useLang()
  const { state } = useLocation()
  const [params, update] = useSearchParams()
  const ref = params.get("signature")
  const n = params.get("page") || "1"
  const query = new URLSearchParams({ page: n })
  if (ref) query.set("signature", ref)
  const { data: p, error, retry } = useQuery<Review>("performance/forward/" + id + "?" + query)
  const back =
    typeof state?.from === "string" && state.from.startsWith("/analytics?")
      ? state.from
      : "/analytics?report=forward&metric=watch"
  function current() {
    if (ref || n !== "1") update({}, { replace: true, state })
    else retry()
  }
  const source = "/work/ocean-bookings/" + id
  if (!p)
    return (
      <div className="stack">
        <Load error={error} />
        {error && (
          <div className="actions">
            <button className="btn primary" onClick={current}>
              {t("读取最新记录", "Read latest")}
            </button>
            <Link className="btn" to={source}>
              {t("查看原订舱", "Open booking")}
            </Link>
            <Link className="link" to={back}>
              {t("返回报表", "Back to report")}
            </Link>
          </div>
        )}
      </div>
    )
  return (
    <div className="stack bk-desk">
      <Heading
        title={
          <>
            {t("订舱核对", "Booking review")} · {p.number} <span className="badge">{status(p, t)}</span>
          </>
        }
        subtitle={[workspace.name, p.customer_ref, p.day, p.zone].filter(Boolean).join(" · ")}
        back={back}
        actions={
          <>
            <button className="icon" onClick={current} aria-label={t("读取最新记录", "Read latest")}>
              <RefreshCw size={16} />
            </button>
            <Link className="btn primary" to={p.source}>
              {t("查看原订舱", "Open booking")}
              <ArrowRight size={15} />
            </Link>
          </>
        }
      />
      <FollowUp p={p} />
      <Reference
        p={p}
        go={(page) => update({ page: String(page), signature: p.signature }, { replace: true, state })}
      />
    </div>
  )
}
