// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useApp, useLang } from "../api"
import { day, finance, type T } from "../labels"
import { Flag, FormFooter, Modal, useSubmit } from "../ui"
import type { Bill, Contact } from "./data"

export const events = (t: T) => ({
  delivered: t("登记交接", "Log delivery"),
  disputed: t("登记异议", "Open dispute"),
  resolved: t("解决异议", "Resolve dispute"),
})
const history = (t: T) => ({
  delivered: t("交接凭据", "Delivered"),
  disputed: t("提出异议", "Disputed"),
  resolved: t("解决异议", "Resolved"),
})
const channels = (t: T): Record<string, string> => ({
  email: t("邮件", "Email"),
  portal: t("门户", "Portal"),
  edi: "EDI",
  courier: t("快递", "Courier"),
  meeting: t("当面", "In person"),
  phone: t("电话", "Phone"),
  other: t("其他", "Other"),
})

export function Handover({
  bill: b,
  event,
  close,
}: {
  bill: Bill
  event: Contact["event"]
  close: () => void
}) {
  const { t } = useLang(),
    { members, user, api, notice, refresh } = useApp()
  const disputed = event === "disputed",
    label = events(t)[event]
  const client = event === "resolved" && !!b.contacts.find((x) => x.event === "disputed")?.delivery
  const save = useSubmit(async (d, key) => {
    await api("bills/" + b.id + "/contact", {
      data: { event, ...Object.fromEntries(d) },
      key,
      version: b.version,
    })
    notice(t("已记录", "Recorded") + " · " + label)
    refresh()
    close()
  })
  return (
    <Modal title={label} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <Flag danger={disputed}>
            {event === "delivered"
              ? t(
                  "只登记已经发生的交接。系统不会发送邮件。",
                  "Record actual delivery or receipt. No message is sent.",
                )
              : disputed
                ? t(
                    "提交后暂停该账单的全部核销。",
                    "This suspends settlement of all lines on this bill.",
                  )
                : t("记录处置依据后允许继续核销。", "Record the resolution to resume settlement.")}
          </Flag>
          <div className="form-grid">
            <label>
              {t("实际日期", "Actual date")}
              <input
                type="date"
                required
                name="occurred_on"
                max={day()}
                min={b.issue_on}
                defaultValue={day()}
              />
            </label>
            <label>
              {t("渠道", "Channel")}
              <select name="channel">
                {Object.entries(channels(t)).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            {disputed && (
              <>
                <label>
                  {t("跟进人", "Assigned to")}
                  <select
                    name="owner"
                    required
                    defaultValue={members.find((x) => x.user === user.id)?.id}
                  >
                    {members
                      .filter((x) => x.active && finance.includes(x.role))
                      .map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name || m.username}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  {t("处置期限", "Follow up by")}
                  <input type="date" required name="due_on" defaultValue={day(1)} min={b.issue_on} />
                </label>
              </>
            )}
          </div>
          <label>
            {t("交接对象", "Counterparty")}
            <input name="party" maxLength={160} required defaultValue={b.party} />
          </label>
          <label>
            {t("往来凭据", "Evidence")}
            <input name="evidence" required maxLength={300} />
          </label>
          <label>
            {event === "delivered"
              ? t("交接备注", "Notes")
              : disputed
                ? t("异议原因", "Dispute reason")
                : t("处理结果", "Resolution")}
            <textarea name="reason" required={event !== "delivered"} rows={3} maxLength={300} />
          </label>
          {client && (
            <label>
              {t("答复客户（门户可见）", "Response visible to the customer")}
              <textarea name="reply" rows={3} maxLength={300} required />
              <small>
                {t(
                  "上方凭据与处理结果仅内部可见。",
                  "Evidence and the internal resolution remain private.",
                )}
              </small>
            </label>
          )}
        </div>
        <FormFooter error={save.error} busy={save.busy} close={close} submit={t("确认记录", "Record")} />
      </form>
    </Modal>
  )
}

export function Contacts({ bill: b }: { bill: Bill }) {
  const { t } = useLang()
  if (!b.contacts.length) return null
  return (
    <section className="card">
      <div className="card-header">
        <h2>{t("交接与异议", "Delivery & disputes")}</h2>
      </div>
      {b.contacts.map((x) => (
        <div className="bill-event" key={x.id}>
          <div>
            <b>{history(t)[x.event]}</b>
            <small>
              {x.occurred_on} · {x.actor}
            </small>
          </div>
          <div>
            <strong>{x.party}</strong> · {channels(t)[x.channel]}
            <p>{x.reason}</p>
            {x.reply && (
              <p>
                {t("答复客户", "Customer response")} · {x.reply}
              </p>
            )}
            <small>{x.evidence}</small>
          </div>
          {x.owner && (
            <div>
              {x.owner}
              <small>
                {t("跟进时限", "Follow up by")} {x.due_on}
              </small>
            </div>
          )}
        </div>
      ))}
    </section>
  )
}
