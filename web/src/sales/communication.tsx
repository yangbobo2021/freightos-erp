// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { MessagesSquare, Check, ArrowRight, Send, ClipboardCheck } from "lucide-react"
import { day, sales, timestamp, type T } from "../labels"
import { useApp, useLang, useQuery } from "../api"
import { nameOf, type Vocabulary } from "../movement"
import { DownloadButton, Modal, FormFooter, Flag, DetailList, useSubmit } from "../ui"
import { Card } from "../panels"
import { totalText } from "../prices"
import type { Quote, Publication } from "../types"
import "./communication.css"

const events: Vocabulary = {
  issued: ["已出具", "Issued"],
  received: ["客户收悉", "Received"],
  accepted: ["客户已接受", "Accepted"],
  follow: ["跟进", "Follow-up"],
  change: ["客户要求改价", "Revision requested"],
  declined: ["客户拒绝", "Declined"],
  closed: ["不再改报", "Repricing closed"],
}
export const channels: Vocabulary = {
  email: ["邮件", "Email"],
  message: ["即时消息", "Message"],
  call: ["电话", "Phone"],
  meeting: ["会谈", "Meeting"],
  client_system: ["客户系统", "Customer system"],
  edi: ["电子数据交换", "EDI"],
}
const special: Vocabulary = {
  internal: ["内部处理", "Internal"],
  conversion: ["成交凭据", "Conversion evidence"],
  portal: ["客户自助", "Customer portal"],
}
export const decisionName = (t: T, key: string) => nameOf(t, events, key)
const risks: Vocabulary = {
  rate: ["运价已停用或失效，请重新核价。", "The rate is inactive or invalid. Reprice this quote."],
  changed: [
    "运价表已有更新。本次报价仍按保存的计费快照核算，请核实差异。",
    "A newer rate is available. This quote retains its original pricing. Verify the difference.",
  ],
  deadline: [
    "当前时效不足以满足客户要求，请重新核价。",
    "The latest estimate exceeds the requested arrival date. Reprice.",
  ],
  unrated: ["请在审批前补充预计到达日。", "Enter an estimated arrival date before approval."],
  estimate: ["预计到达日已过，请重新核实。", "The estimated arrival is in the past. Recheck the offer."],
}
const basis: Vocabulary = {
  calendar: ["协议日历", "Contract calendar"],
  rate: ["运价时效", "Rate transit"],
  manual: ["销售估计", "Sales estimate"],
}
export const hold = (q: Quote) => q.source_changed || q.exchange.risks.some((r) => r !== "changed")
export function Timing({ q, customer = false }: { q: Quote; customer?: boolean }) {
  const { t } = useLang(),
    timing = q.timing
  if (!timing.estimated && !timing.requested && !q.customer_terms) return null
  return (
    <section className="quotation-timing">
      {timing.requested && (
        <span>
          {t("客户要求到达", "Requested arrival")} <strong>{timing.requested}</strong>
        </span>
      )}
      {timing.estimated && (
        <span>
          {t("预计到达", "Expected arrival")} <strong>{timing.estimated}</strong>
          {!customer && timing.basis && <small> · {nameOf(t, basis, timing.basis)}</small>}
        </span>
      )}
      {q.customer_terms && (
        <div>
          <b>{t("对客服务条款", "Terms")}</b>
          <p>{q.customer_terms}</p>
        </div>
      )}
    </section>
  )
}

type FormMode = "issue" | "respond" | "discontinue"
function RecordExchange({ q, mode, close }: { q: Quote; mode: FormMode; close: () => void }) {
  const { t } = useLang(),
    { api, user, refresh, members, notice } = useApp()
  const issue = mode === "issue",
    stop = mode === "discontinue",
    confirmed = q.exchange.release
  const expired = q.valid_until < day()
  const decisions =
    expired || q.source_changed
      ? ["change", "declined"]
      : [
          "follow",
          ...(confirmed?.status === "received" ? [] : ["received"]),
          "accepted",
          "change",
          "declined",
        ]
  const [kind, pick] = useState(decisions[0])
  const follow = issue || ["follow", "received"].includes(kind)
  const terminal = stop || (!issue && ["change", "declined"].includes(kind))
  const allowed = members.filter((m) => m.active && sales.includes(m.role))
  const owner = allowed.find((m) => m.id === confirmed?.owner) || allowed.find((m) => m.user === user.id)
  const save = useSubmit(async (form, key) => {
    const body = Object.fromEntries(form.entries())
    const data = issue ? { ...body, digest: q.exchange.digest } : stop ? body : { ...body, kind }
    await api("quotes/" + q.id + "/" + mode, { key, version: q.version, data })
    refresh()
    notice(t("报价记录已更新", "Quote history saved"))
    close()
  })
  return (
    <Modal
      locked={save.busy}
      title={
        issue
          ? t("登记出具报价", "Record issue")
          : stop
            ? t("结束改报", "Close repricing")
            : t("登记客户反馈", "Record customer response")
      }
      close={close}
    >
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <div className="exchange-summary">
            <strong>
              {q.number} · {q.customer_snapshot.name}
            </strong>
            <span>
              {q.origin} → {q.destination} · {q.carrier}
            </span>
            <b>{totalText(q.totals, "sell", true)}</b>
            <small>
              {t("报价有效至", "Valid through")} {q.valid_until}
            </small>
          </div>
          {issue && (
            <>
              <Flag>
                {t(
                  "仅记录实际已交付的客户报价。系统会保存本次对外内容，不会发送邮件。",
                  "Record an actual handoff. This saves the customer terms without sending mail.",
                )}
              </Flag>
              <label>
                {t("收件对象", "Recipient")}
                <input
                  name="recipient"
                  defaultValue={q.customer_snapshot.email || q.customer_snapshot.contact}
                  maxLength={240}
                  required
                />
              </label>
            </>
          )}
          {mode === "respond" && (
            <label>
              {t("本次进展", "Outcome")}
              <select name="kind" value={kind} onChange={(e) => pick(e.target.value)}>
                {decisions.map((k) => (
                  <option value={k} key={k}>
                    {decisionName(t, k)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {!stop && (
            <>
              <div className="form-grid">
                <label>
                  {t("沟通渠道", "Channel")}
                  <select
                    name="channel"
                    defaultValue={
                      confirmed && confirmed.channel in channels ? confirmed.channel : "email"
                    }
                  >
                    {Object.keys(channels).map((k) => (
                      <option value={k} key={k}>
                        {nameOf(t, channels, k)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {issue ? t("出具日期", "Issued on") : t("实际日期", "Contact date")}
                  <input
                    name="event_on"
                    type="date"
                    min={confirmed?.last_on}
                    defaultValue={day()}
                    max={day()}
                    required
                  />
                </label>
              </div>
              {follow && (
                <div className="form-grid">
                  <label>
                    {t("跟进人", "Owner")}
                    <select name="owner" defaultValue={owner?.id} required>
                      {allowed.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name} · {m.username}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    {t("下次跟进日", "Follow up on")}
                    <input
                      name="follow_on"
                      type="date"
                      min={day()}
                      max={q.valid_until}
                      defaultValue={q.valid_until < day(2) ? q.valid_until : day(2)}
                      required
                    />
                  </label>
                </div>
              )}
            </>
          )}
          <label>
            {issue
              ? t("出具凭据", "Handoff evidence")
              : stop
                ? t("结束依据", "Reason for closing")
                : t("反馈凭据与要求", "Evidence and instructions")}
            <textarea name={stop ? "reason" : "evidence"} required maxLength={300} rows={3} />
          </label>
          {terminal && (
            <Flag danger>
              {stop
                ? t(
                    "将关闭改价待办，保留客户要求。",
                    "Close this request and retain the customer's instructions.",
                  )
                : kind === "change"
                  ? t(
                      "本报价将作废，可据此另建替代报价并重新审批。",
                      "Void this offer. A new quotation will need approval.",
                    )
                  : t("将按客户拒绝作废这份报价。", "This records a refusal and voids the offer.")}
            </Flag>
          )}
          {mode === "respond" && kind === "accepted" && (
            <Flag>
              {t(
                "只记录客户同意。核实成交后再转单，届时生成预估收支。",
                "Record the customer's consent. Conversion and charge estimates are separate.",
              )}
            </Flag>
          )}
          {issue && <div className="file-hash">SHA-256 · {q.exchange.digest}</div>}
        </div>
        <FormFooter
          close={close}
          busy={save.busy}
          danger={terminal}
          error={save.error}
          submit={
            stop
              ? t("结束改报", "Close request")
              : issue
                ? t("登记出具", "Record issue")
                : t("保存反馈", "Save response")
          }
        />
      </form>
    </Modal>
  )
}

function History({ release: r }: { release: Publication }) {
  const { t } = useLang(),
    { members } = useApp()
  const actor = (id: number | null) => members.find((m) => m.id === id)?.name || "—"
  return (
    <>
      <DetailList
        items={[
          [t("出具对象", "Recipient"), r.recipient],
          [t("出具版本", "Version issued"), "v" + r.version + " · " + r.issued_on],
          [t("跟进人", "Owner"), actor(r.owner)],
          [t("下次跟进", "Next contact"), r.follow_on],
        ]}
      />
      <div className="client-events">
        {r.events.map((v) => (
          <div key={v.id}>
            <span>
              {v.on} · <b>{decisionName(t, v.kind)}</b>
            </span>
            <p>{v.evidence}</p>
            <small title={timestamp(v.logged_at)}>
              {nameOf(t, { ...channels, ...special }, v.channel)} · {v.client || actor(v.actor)}{" "}
              {v.follow_on && " → " + v.follow_on}
            </small>
          </div>
        ))}
      </div>
      <div className="file-hash">SHA-256 · {r.digest}</div>
    </>
  )
}

type Recipient = { id: number; version: number; label: string }
function Handoff({ q, targets, close }: { q: Quote; targets: Recipient[]; close: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp(),
    hide = !!q.exchange.release
  const [selected, choose] = useState(targets.length === 1 ? String(targets[0].id) : "")
  const title = hide
    ? t("收回门户查阅", "Remove portal access")
    : t("发布到客户门户", "Publish to client portal")
  const save = useSubmit(async (form, key) => {
    const recipient = targets.find((v) => String(v.id) === selected)
    if (!hide && !recipient) throw Error(t("请重新确认接收人。", "Verify the recipient again."))
    const data = {
      ...Object.fromEntries(form),
      ...(hide
        ? {}
        : { contact: recipient?.id, contact_version: recipient?.version, digest: q.exchange.digest }),
    }
    await api("quotes/" + q.id + (hide ? "/hide" : "/publish"), { data, key, version: q.version })
    refresh()
    notice(
      hide ? t("已收回查阅", "Portal access removed") : t("已向客户发布报价", "Published to client"),
    )
    close()
  })
  return (
    <Modal title={title} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <div className="exchange-summary">
            <strong>
              {q.number} · {q.customer_snapshot.name}
            </strong>
            <span>
              {q.origin} → {q.destination} · {q.carrier}
            </span>
            <b>{totalText(q.totals, "sell", true)}</b>
            <small>
              {t("报价有效至", "Valid through")} {q.valid_until}
            </small>
          </div>
          {hide ? (
            <>
              <strong>{q.exchange.release?.recipient}</strong>
              <Flag danger>
                {t(
                  "门户即刻停止查阅和回复。已下载的文件、回执和报价状态保持不变。",
                  "Portal access and replies will stop. Downloaded copies, replies and quote status remain.",
                )}
              </Flag>
              <label>
                {t("收回原因", "Reason")}
                <textarea required name="reason" maxLength={300} />
              </label>
            </>
          ) : (
            <>
              <Flag>
                {t(
                  "选定联系人将立即看到此版报价和服务条款，可下载并答复。",
                  "The selected contact can immediately read, download and respond to this offer and its terms.",
                )}
              </Flag>
              <label>
                {t("接收人", "Recipient")}
                <select
                  name="recipient"
                  value={selected}
                  required
                  onChange={(e) => choose(e.target.value)}
                >
                  <option value="">{t("请选择", "Select a contact")}</option>
                  {targets.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("跟进日期", "Follow up on")}
                <input
                  type="date"
                  name="follow_on"
                  defaultValue={day()}
                  min={day()}
                  max={q.valid_until}
                  required
                />
              </label>
              <label>
                {t("核对依据 · 仅内部可见", "Review evidence · internal only")}
                <textarea name="evidence" maxLength={300} required />
              </label>
              <div className="file-hash">SHA-256 · {q.exchange.digest}</div>
            </>
          )}
        </div>
        <FormFooter
          busy={save.busy}
          error={save.error}
          close={close}
          danger={hide}
          submit={hide ? t("确认收回", "Remove access") : t("确认发布", "Publish offer")}
        />
      </form>
    </Modal>
  )
}
export function CustomerContact({ q }: { q: Quote }) {
  const { t } = useLang(),
    { workspace, open } = useApp()
  const seller = sales.includes(workspace.role)
  const [mode, set] = useState<FormMode>()
  const x = q.exchange,
    r = x.release
  const active = seller && q.state === "approved"
  const [publish, toggle] = useState(false)
  const available = active && !r && !hold(q) && q.valid_until >= day()
  const targets = useQuery<Recipient[]>(available ? "quotes/" + q.id + "/recipients" : null)
  const reprice = r?.status === "change" && !r.abandoned_at && !x.replacement && seller
  const revise = () =>
    open({
      kind: "quotes",
      initial: {
        revision_of: q.id,
        revision_version: q.version,
        opportunity: q.opportunity?.id,
        opportunity_version: q.opportunity?.version,
        enquiry: q.enquiry,
        enquiry_version: x.source_version,
        customer: q.customer,
        origin: q.origin,
        destination: q.destination,
        category: q.category,
        mode: q.mode,
        direction: q.direction,
        equipment: q.equipment,
        quantity: q.quantity,
        goods: q.goods,
        volume: q.volume,
        weight: q.weight,
        ready_on: q.ready_on,
        customer_terms: q.customer_terms,
        basis: q.basis,
        currency: q.currency,
        increment: q.increment,
        divisor: q.divisor,
        carrier: q.carrier,
      },
    })
  if (!r && !x.previous && !x.replacement && !x.risks.length && q.state !== "approved") return null
  return (
    <Card
      title={
        <>
          <MessagesSquare size={17} />
          {t("客户报价往来", "Quote correspondence")}
        </>
      }
      actions={r && <span className="client-reply">{decisionName(t, r.status)}</span>}
    >
      <div className="stack">
        {x.risks.map((risk) => (
          <Flag danger={risk !== "changed"} key={risk}>
            {nameOf(t, risks, risk)}
          </Flag>
        ))}
        {x.previous && (
          <Link className="link" to={"/quotes/" + x.previous.id}>
            {t("改报自", "Replaces")} · {x.previous.number} ↗
          </Link>
        )}
        {x.replacement && (
          <Link className="link" to={"/quotes/" + x.replacement.id}>
            {t("替代报价", "Replacement")} · {x.replacement.number} ↗
          </Link>
        )}
        {!r && q.state === "approved" && (
          <span className="hint">{t("尚未登记向客户出具。", "No customer handoff recorded.")}</span>
        )}
        {r && r.status === "accepted" && q.state === "approved" && (
          <Flag>
            <Check size={15} />{" "}
            {t("已登记客户同意，仍需核实转单。", "Customer accepted. Conversion is pending.")}
          </Flag>
        )}
        {publish && <Handoff q={q} targets={targets.data || []} close={() => toggle(false)} />}
        {available && !!targets.data?.length && (
          <button className="btn primary" onClick={() => toggle(true)}>
            <Send size={15} />
            {t("发布到客户门户", "Publish to client portal")}
          </button>
        )}
        {available && targets.error && (
          <button className="link" onClick={targets.retry}>
            {t("重新加载门户联系人", "Reload portal contacts")}
          </button>
        )}
        {r?.channel === "portal" &&
          (r.hidden_at ? (
            <span className="hint">
              {t("已收回门户查阅", "Portal access removed")} · {timestamp(r.hidden_at)}
            </span>
          ) : (
            seller && (
              <button className="btn" onClick={() => toggle(true)}>
                {t("收回门户查阅", "Remove portal access")}
              </button>
            )
          ))}
        {available && (
          <button className="btn" onClick={() => set("issue")}>
            <Send size={15} />
            {t("登记出具报价", "Record issue")}
          </button>
        )}
        {active && r && ["issued", "received"].includes(r.status) && (
          <button className="btn" onClick={() => set("respond")}>
            <ClipboardCheck size={16} />
            {t("登记客户反馈", "Record customer response")}
          </button>
        )}
        {reprice && (
          <div className="actions">
            {!q.source_changed ? (
              <button type="button" className="btn primary" onClick={revise}>
                {t("重新核价", "Reprice")} <ArrowRight size={14} />
              </button>
            ) : (
              <Link className="link" to={"/inbox/" + q.enquiry}>
                {t("核实最新委托", "Check amended enquiry")}
              </Link>
            )}
            <button className="btn" onClick={() => set("discontinue")}>
              {t("结束改报", "Close repricing")}
            </button>
          </div>
        )}
        {r && (
          <>
            <History release={r} />
            <div className="actions">
              <DownloadButton
                path={"quotes/" + q.id + "/released_copy"}
                name={q.number + "-v" + r.version + ".json"}
                label={t("下载出具记录 · JSON", "Download issued copy · JSON")}
              />
            </div>
          </>
        )}
      </div>
      {mode && <RecordExchange q={q} mode={mode} close={() => set(undefined)} />}
    </Card>
  )
}
