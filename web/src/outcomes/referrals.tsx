// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ArrowRight, Send, UsersRound } from "lucide-react"
import { useNavigate } from "react-router-dom"
import { useApp, useLang } from "../api"
import { day, roles, timestamp } from "../labels"
import { Modal, useSubmit, FormFooter, Flag } from "../ui"
import { nameOf, type Vocabulary } from "../movement"
import type { Role } from "../types"
import type { Brief } from "../decisions"

type Entry = {
  id: number
  sender: string
  recipient: string
  role: Role
  created: string
  due_on: string
  purpose: string
  state: string
  note: string
  responder: string
  answered: string | null
  reason: string
}
export type Assignment = {
  history: Entry[]
  current: (Entry & { mine: boolean; available: boolean; recall: boolean }) | null
  choices: Record<string, Role[]>
  can_act: boolean
  can_revise: boolean
}
const titles: Vocabulary = {
  price: ["核实并比价", "Verify and price"],
  refer: ["移交方案", "Refer plan"],
  returned: ["退回移交", "Return to sender"],
  recalled: ["收回移交", "Recall handover"],
}
const statuses: Vocabulary = {
  priced: ["已生成定价方案", "Pricing prepared"],
  executed: ["已执行", "Applied"],
  declined: ["未采纳", "Declined"],
  returned: ["已退回", "Returned"],
  recalled: ["已收回", "Recalled"],
}
const purposes: Vocabulary = {
  price: ["交给定价", "Request pricing"],
  review: ["复核并执行", "Review and act"],
}
type Action = "price" | "returned" | "recalled" | "refer"

function Route({ row, op, close }: { row: Brief; op: Action; close: () => void }) {
  const { members, workspace, user, api, refresh, notice } = useApp()
  const { t } = useLang()
  const navigate = useNavigate()
  const a = row.assignment
  const [which, pick] = useState(Object.keys(a.choices)[0])
  const choices = members.filter(
    (m) =>
      m.active &&
      m.user !== user.id &&
      m.id !== row.actor &&
      workspace.roles.includes(m.role) &&
      a.choices[which]?.includes(m.role),
  )
  const submit = useSubmit(async (form, key) => {
    const reason = form.get("reason")
    const path = op === "price" || op === "refer" ? op : "release"
    const result = await api<{ id?: number }>("briefs/" + row.id + "/" + path, {
      data:
        op === "refer"
          ? { recipient: form.get("recipient"), purpose: which, due_on: form.get("due"), note: reason }
          : op === "price"
            ? { verified: form.has("verified"), reason }
            : { decision: op, reason },
      key,
      version: row.version,
    })
    close()
    refresh()
    notice(t("移交记录已更新", "Handover updated"))
    if (op === "returned") navigate("/decisions")
    if (op === "price") navigate("/studio/" + result.id)
  })
  const title = nameOf(t, titles, op)
  return (
    <Modal title={title} close={close} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <strong>
            {row.number} · {row.title}
          </strong>
          {op === "refer" && (
            <>
              <label>
                {t("办理目的", "Purpose")}
                <select value={which} onChange={(e) => pick(e.target.value)}>
                  {Object.keys(a.choices).map((k) => (
                    <option value={k} key={k}>
                      {nameOf(t, purposes, k)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("接收人", "Assigned to")}
                <select key={which} required name="recipient" defaultValue="">
                  <option disabled value="">
                    {t("选择另一位同事", "Select another member")}
                  </option>
                  {choices.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name} · {m.username} · {t(...roles[m.role])}
                    </option>
                  ))}
                </select>
              </label>
              {!choices.length && (
                <Flag danger>
                  {t("暂无本机构符合条件的其他成员。", "No other eligible members in this office.")}
                </Flag>
              )}
              <label>
                {t("处理期限", "Due date")}
                <input type="date" name="due" required min={day()} defaultValue={day()} />
              </label>
              <p className="hint">
                {t(
                  "指定人可查看本方案及原文，移交期间仅由指定人办理。请核实资料共享范围。",
                  "The recipient can see the plan and source text. Confirm the scope. Only the recipient may act while assigned.",
                )}
              </p>
            </>
          )}
          {op === "price" && (
            <>
              <Flag>
                {t(
                  "将按你的定价权限生成待确认方案，保留操作员原方案。不会生成报价或对外发送。",
                  "Creates a separate pricing plan under your permissions and retains the original. No quote is created or sent.",
                )}
              </Flag>
              <label className="effect-confirm">
                <input type="checkbox" name="verified" required />
                {t(
                  "已核实原文、客户和全部委托字段",
                  "I verified the original request, customer and all shipment fields",
                )}
              </label>
            </>
          )}
          <label>
            {t("办理依据 · 移交双方可见", "Reason · visible to both parties")}
            <textarea name="reason" required maxLength={600} rows={3} />
          </label>
        </div>
        <FormFooter close={close} {...submit} submit={title} />
      </form>
    </Modal>
  )
}

export function Handover({ row }: { row: Brief }) {
  const { t } = useLang()
  const [op, show] = useState<Action>()
  const { choices, current: x, history } = row.assignment
  const link = (op: Action) => (
    <button className={"btn " + (op === "price" ? "primary" : "")} onClick={() => show(op)}>
      {op === "refer" && <Send size={14} />}
      {nameOf(t, titles, op)}
    </button>
  )
  if (!x && !history.length && !Object.keys(choices).length) return null
  return (
    <section className="plan-referral">
      <div className="plan-route">
        <strong>
          <UsersRound size={17} />
          {x ? nameOf(t, purposes, x.purpose) : t("岗位协作", "Team review")}
        </strong>
        <div className="actions">
          {!!Object.keys(choices).length && link("refer")}
          {x?.recall && link("recalled")}
          {x?.mine && link("returned")}
          {x?.mine && x.purpose === "price" && link("price")}
        </div>
      </div>
      {x && (
        <div className="plan-transfer">
          <strong>
            {x.sender} <ArrowRight size={14} /> {x.recipient} · {t(...roles[x.role])}
          </strong>
          <span>
            {t("处理期限", "Due")} · {x.due_on}
          </span>
          <p>{x.note}</p>
          {!x.available && (
            <Flag danger>
              {t("接收人岗位已变动，请收回后重新移交。", "Recipient unavailable. Recall to reassign.")}
            </Flag>
          )}
        </div>
      )}
      {!!history.length && (
        <details>
          <summary>
            {t("移交记录", "Handover history")} · {history.length}
          </summary>
          {history.map((h) => (
            <div key={h.id} className="plan-transfer">
              <b>
                {nameOf(t, statuses, h.state)} · {nameOf(t, purposes, h.purpose)}
              </b>
              <span>
                {h.sender} → {h.recipient} · {timestamp(h.created)}
              </span>
              <p>{h.note}</p>
              <span>
                {h.responder} · {h.answered && timestamp(h.answered)}
              </span>
              {h.reason && <p>{h.reason}</p>}
            </div>
          ))}
        </details>
      )}
      {op && <Route row={row} op={op} close={() => show(undefined)} />}
    </section>
  )
}
