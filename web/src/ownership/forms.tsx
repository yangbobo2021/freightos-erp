// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useRef, useState, type FormEvent } from "react"
import { Link, useNavigate } from "react-router-dom"
import { ArrowRight, Check, UserRoundCog } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { leads, roles, timestamp } from "../labels"
import { Load } from "../ui"
import { commands, owner, root, type Command, type Detail, type Person, type Roster } from "./data"

function useCommit() {
  const { api, notice, refresh } = useApp(),
    { t } = useLang()
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("")
  const state = useRef({ running: false, signature: "", key: "" })
  async function commit(path: string, data: unknown, version: number, done: () => void) {
    if (state.current.running) return
    const signature = JSON.stringify([path, data, version])
    if (state.current.signature !== signature)
      state.current = { running: false, signature, key: crypto.randomUUID() }
    state.current.running = true
    setBusy(true)
    setError("")
    try {
      await api(path, { data, version, key: state.current.key })
      notice(t("责任记录已更新", "Responsibility updated"))
      done()
      refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      state.current.running = false
      setBusy(false)
    }
  }
  return { commit, busy, error }
}

function Choices({ people, except }: { people: Person[]; except?: number }) {
  const { t } = useLang()
  return (
    <>
      {people
        .filter((x) => x.id !== except)
        .map((x) => (
          <option key={x.id} value={x.id}>
            {x.name} · {t(...roles[x.role])}
          </option>
        ))}
    </>
  )
}

function ErrorNote({ error, retry }: { error: string; retry: () => void }) {
  const { t } = useLang()
  return error ? (
    <div role="alert" className="ow-error">
      {error}{" "}
      <button className="link" type="button" onClick={retry}>
        {t("重新核对", "Review latest")}
      </button>
    </div>
  ) : null
}

type ActionData = {
  action: Command
  reason: string
  recipient?: number
  follow_at?: string
  basis: string
}

function CommandForm({
  action,
  d,
  cancel,
  retry,
}: {
  action: Command
  d: Detail
  cancel: () => void
  retry: () => void
}) {
  const { t } = useLang(),
    { workspace } = useApp()
  const { commit, error, busy } = useCommit()
  const [review, setReview] = useState<ActionData | null>(null)
  const go = useNavigate()
  const x = d.item
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (review) {
      void commit(x.to.slice(1), review, x.version, () => {
        if (action === "decline" && !leads.includes(workspace.role))
          go(root + "?scope=incoming", { replace: true })
        else cancel()
      })
      return
    }
    const form = new FormData(e.currentTarget)
    const data: ActionData = { action, reason: String(form.get("reason") || "").trim(), basis: d.basis }
    if (!data.reason) return
    if (action === "propose") data.recipient = Number(form.get("recipient"))
    if (action === "wait" && form.get("follow_at")) data.follow_at = String(form.get("follow_at"))
    setReview(data)
  }
  const message = {
    propose: t(
      "在对方接手前，现任负责人继续跟进。",
      "The current owner remains responsible until acceptance.",
    ),
    decline: t("退回后继续由原负责人推进。", "The current owner keeps this work."),
    withdraw: t("撤回后可重新选择接收人。", "You can choose another recipient after withdrawal."),
    accept: t(
      "确认后由你负责推进，原业务审批规则继续生效。",
      "You take responsibility. Existing approval rules still apply.",
    ),
    take: t("本人接手后由你负责实际经办。", "You will become the handler."),
    wait: t(
      "等待期间仍由现任负责人跟进，节点继续计时。",
      "Ownership and the stage clock continue while waiting.",
    ),
    resume: t("结束本段等待，恢复业务跟进期限。", "End the wait and restore the source deadline."),
  }[action]
  return (
    <form className="ow-form" onSubmit={submit}>
      <h3>{t(...commands[action])}</h3>
      <div className="ow-note">{message}</div>
      <fieldset disabled={!!review || busy}>
        {action === "propose" && (
          <label>
            {t("接收人", "Recipient")}
            <select name="recipient" defaultValue="" required>
              <option disabled value="">
                {t("请选择有权接手的人", "Select a qualified colleague")}
              </option>
              <Choices people={d.candidates} />
            </select>
          </label>
        )}
        {action === "wait" && (
          <label>
            {t("提前跟进时间（可选）", "Earlier follow-up (optional)")} · {d.zone}
            <input
              type="datetime-local"
              name="follow_at"
              max={timestamp(x.target_at).replace(" ", "T")}
            />
          </label>
        )}
        <label>
          {action === "wait"
            ? t("等待原因与下一步", "Reason and next action")
            : t("办理依据", "Reason or reference")}
          <textarea
            name="reason"
            rows={3}
            maxLength={500}
            required
            placeholder={t("记录原因，便于后续核实", "Record the reason for the next person")}
            onInput={(e) =>
              e.currentTarget.setCustomValidity(
                e.currentTarget.value.trim() ? "" : t("请填写具体依据", "Enter a reason"),
              )
            }
          />
        </label>
      </fieldset>
      {review && (
        <div role="status" className="ow-confirm">
          <b>
            {x.number} · {t(...commands[review.action])}
          </b>
          <span>
            {owner(t, x)}{" "}
            {review.recipient && <> → {d.candidates.find((r) => r.id === review.recipient)?.name}</>}
          </span>
          <span>
            {t("原目标", "Original target")} {timestamp(x.expected)}
          </span>
        </div>
      )}
      <ErrorNote
        error={error}
        retry={() => {
          cancel()
          retry()
        }}
      />
      <div className="actions">
        <button className="btn primary" disabled={busy || !!error}>
          {review ? <Check size={16} /> : <ArrowRight size={16} />}
          {review ? t("确认提交", "Confirm") : t("核对变更", "Review change")}
        </button>
        {review && (
          <button className="btn" type="button" disabled={busy} onClick={() => setReview(null)}>
            {t("修改", "Edit")}
          </button>
        )}
        <button className="link" type="button" disabled={busy} onClick={cancel}>
          {t("取消", "Cancel")}
        </button>
      </div>
    </form>
  )
}
export function Manage({ data: d, retry }: { data: Detail; retry: () => void }) {
  const { t } = useLang()
  const [choice, setChoice] = useState<Command>()
  const x = d.item
  if (d.ended) return null
  return (
    <section className="card ow-panel">
      <h2>{t("办理与交接", "Manage work")}</h2>
      {x.pending && (
        <div className="ow-note">
          <b>
            {x.pending.name} · {t("待接手", "Awaiting acceptance")}
          </b>
          <span className={x.pending.late ? "ow-alert" : ""}>
            {t("请在此时间前回复", "Respond by")} {timestamp(x.pending.respond_by)}
          </span>
          {d.recheck_offer && (
            <p className="ow-alert">
              {t(
                "交接依据已变化。请退回或撤回，核对最新状态再发起。",
                "The handover terms changed. Decline or withdraw, check the latest status and send a new offer.",
              )}
            </p>
          )}
          {x.pending.channel === "team" && (
            <Link className="link" to={x.path}>
              {t("去团队任务核对并接手", "Review and accept the assigned task")}
            </Link>
          )}
        </div>
      )}
      {x.reason === "review_gap" && (
        <p>
          {t(
            "需安排另一位有权复核的同事。分派人仍受自审限制。",
            "Find another qualified reviewer. The dispatcher cannot self-approve.",
          )}
        </p>
      )}
      {choice ? (
        <CommandForm action={choice} cancel={() => setChoice(undefined)} d={d} retry={retry} />
      ) : (
        <>
          <div className="actions ow-choices">
            {(["accept", "take", "propose", "resume", "wait", "decline", "withdraw"] as const)
              .filter((k) => d.actions.includes(k))
              .map((k, i) => (
                <button
                  key={k}
                  className={"btn" + (i === 0 && k !== "decline" && k !== "withdraw" ? " primary" : "")}
                  onClick={() => setChoice(k)}
                >
                  {t(...commands[k])}
                </button>
              ))}
          </div>
          {!!d.actions.length && (
            <p className="muted">
              {t(
                "交接不改变原目标。审批、核销和完结仍在原业务办理。",
                "Handover preserves the original target. Approve, settle or close in the source workflow.",
              )}
            </p>
          )}
          {!d.actions.length && x.pending?.channel !== "team" && (
            <p>{t("请在原业务核实当前办理条件。", "Review the current conditions in the source.")}</p>
          )}
        </>
      )}
    </section>
  )
}

function RosterForm({ data: d, retry }: { data: Roster; retry: () => void }) {
  const { t } = useLang(),
    { commit, busy, error } = useCommit()
  const [primary, setPrimary] = useState(d.primary),
    [alternate, setAlternate] = useState(d.alternate || 0)
  const [plan, setPlan] = useState<Record<string, unknown>>()
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (plan) {
      void commit("responsibilities/roster", plan, d.version, () => setPlan(undefined))
      return
    }
    const data = new FormData(e.currentTarget),
      reason = String(data.get("reason") || "").trim()
    if (reason)
      setPlan({
        primary,
        alternate: alternate || null,
        dispatch_minutes: Number(data.get("dispatch_minutes")),
        follow_minutes: Number(data.get("follow_minutes")),
        reason,
      })
  }
  return (
    <div className="ow-side">
      <section className="card ow-panel">
        <h2>
          <UserRoundCog size={19} />
          {t("机构值班安排", "Office duty roster")}
        </h2>
        <form className="ow-form" onSubmit={submit}>
          <fieldset disabled={!!plan || busy}>
            <label>
              {t("当班分派人", "Duty dispatcher")}
              <select
                required
                value={primary}
                onChange={(e) => {
                  const next = Number(e.target.value)
                  if (next === alternate) setAlternate(primary)
                  setPrimary(next)
                }}
              >
                <Choices people={d.leads} />
              </select>
            </label>
            <label>
              {t("值班替补", "Alternate")}
              <select value={alternate} onChange={(e) => setAlternate(Number(e.target.value))}>
                <option value={0}>{t("按机构主管顺序递补", "Use next eligible office lead")}</option>
                <Choices people={d.leads} except={primary} />
              </select>
            </label>
            <label>
              {t("分派与交接回复期限（分钟）", "Dispatch and handover reply time (minutes)")}
              <input
                name="dispatch_minutes"
                type="number"
                required
                min={1}
                max={43200}
                defaultValue={d.dispatch_minutes}
              />
            </label>
            <label>
              {t(
                "无业务期限时的跟进目标（分钟）",
                "Follow-up target without a business deadline (minutes)",
              )}
              <input
                name="follow_minutes"
                type="number"
                required
                min={1}
                max={525600}
                defaultValue={d.follow_minutes}
              />
            </label>
            <label>
              {t("调整原因", "Reason for change")}
              <textarea
                name="reason"
                rows={2}
                required
                maxLength={500}
                onInput={(e) =>
                  e.currentTarget.setCustomValidity(
                    e.currentTarget.value.trim() ? "" : t("请填写原因", "Enter a reason"),
                  )
                }
              />
            </label>
          </fieldset>
          {plan && (
            <div className="ow-confirm" role="status">
              {t(
                "确认后，由以下人员跟进当前及新进入的待分派工作",
                "After confirmation this person will handle existing and new dispatch work",
              )}
              <b>{d.leads.find((r) => r.id === primary)?.name}</b>
            </div>
          )}
          <ErrorNote error={error} retry={retry} />
          <div className="actions">
            <button className="btn primary" disabled={busy || !!error}>
              {plan ? t("确认调整", "Confirm change") : t("核对调整", "Review changes")}
            </button>
            {plan && (
              <button className="btn" type="button" disabled={busy} onClick={() => setPlan(undefined)}>
                {t("返回修改", "Edit")}
              </button>
            )}
          </div>
        </form>
      </section>
      <aside className="card ow-panel">
        <h2>{t("交给谁推进", "Who takes responsibility")}</h2>
        <p>
          {t(
            "优先沿用原业务的有效经办人。尚未确定经办人、调岗或人员停用时，由当班分派人跟进。",
            "Eligible handlers keep their work. The dispatcher follows up on unassigned work and covers staff changes.",
          )}
        </p>
        <p>
          {t(
            "当班人失效时先由替补接管。没有有效替补时，按有效管理员、主管的成员登记次序递补。",
            "The alternate covers an unavailable dispatcher. If needed, the next active administrator, then manager, is chosen in membership order.",
          )}
        </p>
        <p>
          {t(
            "调整只影响后续新时限。已有的客户承诺、分派时限和节点原目标保留。",
            "Changes apply to new deadlines. Existing customer commitments, dispatch deadlines and original targets remain intact.",
          )}
        </p>
        <Link className="link" to="/duties">
          {t("核对岗位交接清单", "Review staff handovers")}
        </Link>
      </aside>
    </div>
  )
}
export function Coverage() {
  const { data, error, retry } = useQuery<Roster>("responsibilities/roster")
  return data ? (
    <RosterForm key={data.version} data={data} retry={retry} />
  ) : (
    <Load error={error} retry={retry} />
  )
}
