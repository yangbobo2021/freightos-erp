// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { ArrowRight, ArrowUpRight, CheckCheck, Edit3 } from "lucide-react"
import { useApp, useLang } from "../api"
import { timestamp } from "../labels"
import { Flag, Spinner, useSubmit } from "../ui"
import { Card } from "../panels"
import { clock } from "../carrier/text"
import { Order, FlightName } from "./booking"
import {
  apiPath,
  url,
  issue,
  policies,
  strategy,
  type Booking,
  type Plan,
  type Review,
  type Detail,
  type Onward,
  type Service,
} from "./data"

function Outline({ plan: p }: { plan: Plan }) {
  const { t } = useLang()
  const w = p.window
  const time = (at: string) =>
    w.zone
      ? new Intl.DateTimeFormat("sv-SE", {
          timeZone: w.zone,
          dateStyle: "short",
          timeStyle: "short",
        }).format(new Date(at))
      : timestamp(at)
  const trimmed = p.rows.filter((r) => r.limited).length
  const late = p.rows.filter((r) => r.choice?.late_days).length
  return (
    <div className="ar-summary">
      <div className="ar-total">
        <b>
          {p.proposed} / {p.rows.length}
        </b>
        <span>{t("有建议的订舱", "Bookings with a plan")}</span>
      </div>
      <div>
        <strong>
          {policies(t)[w.priority]} ·{" "}
          {w.same_carrier
            ? t("限原承运人", "Original carriers")
            : t("可换承运人", "Allow carrier changes")}{" "}
          · {t("最多 " + w.via + " 次转机", "Up to " + w.via + " transfers")}
        </strong>
        <p>
          {t("先覆盖更多订舱。", "Cover more bookings first. ")}
          {strategy(t)[w.priority]}
        </p>
        <p>
          {time(w.earliest)} – {time(w.latest)} {w.zone} · {p.scanned}{" "}
          {t("班在查找范围内", "flights in scope")}
        </p>
        {!!trimmed && (
          <p className="ar-warn">
            {t(
              trimmed + " 笔只比较部分路径，缩小时间窗可再核算。",
              "Routes were capped for " + trimmed + " bookings. Try a shorter window.",
            )}
          </p>
        )}
        {!!late && (
          <p className="ar-late">
            {t(
              late + " 笔预计晚于客户交期",
              "Expected after the customer deadline for " + late + " bookings",
            )}
          </p>
        )}
        {p.status !== "optimal" && (
          <p className="ar-warn">
            {p.status === "timeout"
              ? issue(t, "timeout")
              : t(
                  "限时内找到可行组合，仍可能有更好安排。",
                  "Feasible result within the time limit. Other plans may perform better.",
                )}
          </p>
        )}
      </div>
    </div>
  )
}

export function Leg({ flight: f, added }: { flight: Service; added: boolean }) {
  const { t } = useLang()
  return (
    <div className="ar-leg">
      <div className="ar-leg-name">
        <Link className="link" to={"/work/flights/" + f.id}>
          {f.code}
          <ArrowUpRight size={12} />
        </Link>
        <span>{f.carrier}</span>
        <span className={added ? "ar-change" : ""}>
          {added ? t("新增占舱", "Additional space") : t("沿用舱位", "Space held")}
        </span>
      </div>
      <div className="ar-route">
        <div>
          <b>{f.origin.slice(-3)}</b> · {clock(f.depart)}
        </div>
        <ArrowRight size={15} />
        <div>
          <b>{f.destination.slice(-3)}</b> · {clock(f.arrive)}
        </div>
      </div>
      <small>
        {t("承运截止", "Carrier cut-off")} · {clock(f.cutoff)}
      </small>
    </div>
  )
}

function Explanation({ row: r, flights }: { row: Booking; flights: Map<number, Onward> }) {
  const { t } = useLang()
  const c = r.choice,
    x = r.excluded
  return (
    <div className="ar-solution">
      {c ? (
        <>
          <div className="ar-top">
            <b>{c.operation === "check" ? t("建议保留", "Keep itinerary") : t("建议改配", "Rebook")}</b>
            <span>
              {t("预计抵达日", "Arrival date")} · {c.arrival}
            </span>
            {c.late_days > 0 && (
              <b className="ar-late">{t("晚 " + c.late_days + " 天", c.late_days + " days late")}</b>
            )}
            {c.new_carrier && <b className="ar-warn">{t("涉及其他承运人", "Carrier change")}</b>}
          </div>
          {c.flights.map((id) => (
            <Leg key={id} flight={flights.get(id)!} added={c.added.includes(id)} />
          ))}
          {c.spare !== null && (
            <small>
              {t(
                "最紧转机比最低要求多 " + c.spare + " 分钟",
                "Tightest transfer has " + c.spare + " min above minimum",
              )}
            </small>
          )}
        </>
      ) : (
        <div className="ar-warn">
          {issue(t, r.blocked)}
          {!!r.shared?.length && (
            <p>
              {t("余舱冲突", "Shared space")} · {r.shared.map((id) => flights.get(id)?.code).join(" / ")}
            </p>
          )}
        </div>
      )}
      {x && (
        <details>
          <summary>
            {t("参与比较的路径", "Routes compared")} · {r.tested} / {r.eligible}
            {r.limited ? " · " + t("部分", "Capped") : ""}
          </summary>
          <p>
            {t("窗口内排除航班", "Flights excluded from window")} · {t("承运人", "Carrier")} {x.carrier}{" "}
            · {t("过截止", "Past cut-off")} {x.cutoff} · {t("余舱不足", "Too little space")} {x.capacity}
          </p>
          <p>
            {t("因未备妥排除的完整路径", "Complete routes excluded for readiness")} · {x.ready}
          </p>
          <p>
            {t(
              "在窗口和转机限制内，能满足交期或未约定交期的原路径优先保留。交期核对到机场抵达，未计入清关及派送。",
              "Keep eligible original routes in the search if on time or undated. Deadlines use airport arrival, excluding clearance and delivery.",
            )}
          </p>
        </details>
      )}
    </div>
  )
}

function Capacity({ manifest }: { manifest: Onward[] }) {
  const { t } = useLang()
  if (!manifest.length) return null
  return (
    <Card title={t("整批建议的舱位用量", "Capacity for all suggestions")}>
      <p className="ar-note">
        {t(
          "按计算时余舱扣除整批建议新增的用量。沿用舱位不再扣减，未预支可能释放的舱位。勾选部分办理不改变此表。",
          "Starting space less all proposed additions. Held space is counted once, with no assumed releases. Selecting a subset does not change this table.",
        )}
      </p>
      {manifest.map((f) => (
        <section className="ar-capacity" key={f.id}>
          <FlightName flight={f} />
          <table>
            <thead>
              <tr>
                <th>{t("单位", "Unit")}</th>
                <th>{t("可用", "Free")}</th>
                <th>{t("新增", "Added")}</th>
                <th>{t("预余", "Left")}</th>
              </tr>
            </thead>
            <tbody>
              {(["pieces", "weight", "volume"] as const).map((k) => {
                const free = Number(f.available[k])
                const share = free ? (100 * Number(f.additional[k])) / free : 0
                return (
                  <tr key={k}>
                    <th scope="row">{{ pieces: t("件", "pcs"), weight: "kg", volume: "m³" }[k]}</th>
                    <td>{f.available[k]}</td>
                    <td>
                      {f.additional[k]}
                      <span aria-hidden="true" className="ar-gauge">
                        <i style={{ width: share + "%" }} />
                      </span>
                    </td>
                    <td>{f.after[k]}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </section>
      ))}
    </Card>
  )
}

function Approve({
  row: r,
  checked,
  toggle,
  disabled,
}: {
  row: Booking
  checked: boolean
  toggle: (value: boolean) => void
  disabled: boolean
}) {
  const { t } = useLang()
  const c = r.choice!
  return (
    <fieldset className="ar-approval" disabled={disabled}>
      <label className="check">
        <input
          type="checkbox"
          name={"select-" + r.id}
          checked={checked}
          onChange={(e) => toggle(e.target.checked)}
        />
        {t("办理此笔", "Include booking")} · {r.number}
      </label>
      {checked && (
        <>
          <label>
            {t("核对依据或承运回执", "Verification or carrier reference")}
            <input name={"evidence-" + r.id} required maxLength={300} pattern=".*\S.*" />
          </label>
          {c.late_days > 0 && (
            <label className="check">
              <input type="checkbox" required name={"late-" + r.id} />
              {t("已核实交期风险", "I checked the late arrival risk")}
            </label>
          )}
          {c.new_carrier && (
            <label className="check">
              <input type="checkbox" required name={"carrier-" + r.id} />
              {t("已核实新承运人及改配凭据", "I checked the carrier change and supporting documents")}
            </label>
          )}
        </>
      )}
    </fieldset>
  )
}

type Props = { review: Review; record?: Detail; edit?: () => void; retry?: () => void }
export default function Proposal({ review, record, edit, retry }: Props) {
  const { t } = useLang()
  const { api, notice, refresh } = useApp()
  const navigate = useNavigate()
  const [selected, setSelected] = useState<number[]>([])
  const p = review.proposal
  const flights = new Map(p.manifest.map((f) => [f.id, f]))
  const save = useSubmit(async (form, key) => {
    const approvals = p.rows
      .filter((r) => r.choice && selected.includes(r.id))
      .map((r) => ({
        booking: r.id,
        operation: r.choice!.operation,
        evidence: form.get("evidence-" + r.id),
        accept_late: form.has("late-" + r.id),
        accept_carrier: form.has("carrier-" + r.id),
      }))
    const result = await api<{ id: number; number: string }>(apiPath(p.flight.id), {
      data: { ticket: review.ticket, checked: form.has("checked"), approvals },
      key,
      version: p.flight.version,
    })
    notice(t("已记录内部安排，未对外发送", "Internal changes saved. Nothing sent."))
    refresh()
    navigate(url(p.flight.id, result.id))
    window.scrollTo(0, 0)
  })
  return (
    <form onSubmit={save.run} className="stack">
      {record && <FlightName flight={p.flight} />}
      <Outline plan={p} />
      <div className="ar-grid">
        <div className="stack">
          {p.rows.map((r) => {
            const line = record?.decisions.find((v) => v.booking === r.id)
            return (
              <section key={r.id} className="card ar-proposal">
                <Order booking={r} />
                <Explanation row={r} flights={flights} />
                {record ? (
                  <div className="ar-approval">
                    {line ? (
                      <>
                        <b className="ar-change">
                          {line.operation === "check"
                            ? t("已核对保留", "Retained")
                            : t("已改配", "Rebooked")}{" "}
                          · v{line.version}
                        </b>
                        <span>{line.evidence}</span>
                        {line.accept_late && (
                          <small>{t("已核实交期风险", "Late arrival acknowledged")}</small>
                        )}
                        {line.accept_carrier && (
                          <small>{t("已核实承运人变更", "Carrier change acknowledged")}</small>
                        )}
                      </>
                    ) : (
                      <span>{t("本次未办理", "Outside this confirmation")}</span>
                    )}
                  </div>
                ) : (
                  r.choice && (
                    <Approve
                      row={r}
                      disabled={save.busy}
                      checked={selected.includes(r.id)}
                      toggle={(on) =>
                        setSelected(on ? [...selected, r.id] : selected.filter((i) => i !== r.id))
                      }
                    />
                  )
                )}
              </section>
            )
          })}
          <Capacity manifest={p.manifest} />
        </div>
        <aside>
          <Card title={record ? t("办理结果", "Outcome") : t("确认范围", "Confirm scope")}>
            <div className="ar-criteria">
              <strong>
                {record ? t("本次办理", "Processed") : t("已选", "Selected")} ·{" "}
                {record ? record.decisions.length : selected.length} / {p.rows.length}
              </strong>
              <p>
                {t(
                  "仅更新所选订舱和对应跟进任务。待承运确认的仍需确认，不向承运人或客户发送消息。",
                  "Only selected bookings and linked tasks change. Pending carrier confirmations stay pending. No carrier or customer messages.",
                )}
              </p>
              <p>
                {p.window.zone
                  ? t(
                      "航班时刻按机场当地时间显示。备妥、交期及预计抵达日期使用机构时区。",
                      "Flight times are local to each airport. Ready, due and arrival dates use the office calendar.",
                    ) +
                    " " +
                    p.window.zone
                  : t(
                      "按机场当地日期核对备妥和交期。",
                      "This plan used local airport dates for readiness and deadlines.",
                    )}
              </p>
              {!record && (
                <>
                  {review.ticket && (
                    <>
                      <small>
                        {t(
                          "方案有效期 " + review.valid_seconds / 60 + " 分钟，提交时重查时刻和舱位。",
                          "Valid for " +
                            review.valid_seconds / 60 +
                            " minutes. Times and space are checked again when saving.",
                        )}
                      </small>
                      <label className="check">
                        <input
                          key={selected.join("-")}
                          required
                          type="checkbox"
                          disabled={!selected.length || save.busy}
                          name="checked"
                        />
                        {t("已逐笔核对选择范围和凭据", "I verified the selected bookings and evidence")}
                      </label>
                      {save.error && <Flag danger>{save.error}</Flag>}
                      <button className="btn primary" disabled={save.busy || !selected.length}>
                        {save.busy ? <Spinner /> : <CheckCheck size={16} />}
                        {t("确认办理", "Apply changes")} · {selected.length}
                      </button>
                    </>
                  )}
                  <button type="button" className="btn" disabled={save.busy} onClick={edit}>
                    <Edit3 size={15} />
                    {t("调整条件", "Edit search")}
                  </button>
                  {save.error && (
                    <button type="button" className="link" disabled={save.busy} onClick={retry}>
                      {t("刷新并重新选择", "Refresh to start over")}
                    </button>
                  )}
                </>
              )}
            </div>
          </Card>
        </aside>
      </div>
    </form>
  )
}
