// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useApp, useLang } from "../api"
import { FormFooter, Modal, useSubmit } from "../ui"
import { day, finance, precision } from "../labels"
import { actions, active, channels, note, type Case, type Kind } from "./data"

export function Follow({ row, close, done }: { row: Case; close: () => void; done: () => void }) {
  const { api, notice, members, user, refresh } = useApp(),
    { t } = useLang()
  const suggest = row.advice.action
  const payable = Number(row.collectible) > 0
  const open = active(row.promise)
  const options = (
    ["contact", "promise", "reconcile", "escalate", "assign", "wait", "release", "close"] as Kind[]
  ).filter((k) => {
    if (k === "close") return !Number(row.balance) && !open
    if (k === "promise") return payable && !open
    if (k === "contact") return payable
    if (k === "release") return open
    return true
  })
  const [kind, select] = useState<Kind>(options.find((k) => k === suggest) || "assign")
  const owners = members.filter((m) => m.active && finance.includes(m.role))
  const owner = owners.find((m) => m.id === row.owner) || owners.find((m) => m.user === user.id)
  const save = useSubmit(async (fd, key) => {
    await api("collections", {
      key,
      data: { ...Object.fromEntries(fd), party: row.party, currency: row.currency, digest: row.digest },
    })
    notice(t("已登记跟进记录", "Follow-up recorded"))
    refresh()
    done()
  })
  return (
    <Modal title={t("登记跟进", "Record follow-up")} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <div>
            <b>
              {row.party} · {row.currency} {row.collectible}
            </b>
            <p>
              {t("建议", "Suggested")} · {actions(t)[suggest]}　{note(row, t)}
            </p>
          </div>
          <div className="form-grid">
            <label>
              {t("实际处理", "Action taken")}
              <select name="kind" value={kind} onChange={(e) => select(e.target.value as Kind)}>
                {options.map((k) => (
                  <option key={k} value={k}>
                    {k === "contact" ? t("已联系客户", "Contacted") : actions(t)[k]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("负责人", "Owner")}
              <select name="owner" required defaultValue={owner?.id || ""}>
                <option disabled value="">
                  {t("选择负责人", "Select owner")}
                </option>
                {owners.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.username}
                  </option>
                ))}
              </select>
            </label>
            {(kind === "contact" || kind === "promise") && (
              <label>
                {t("联系渠道", "Contact via")}
                <select name="channel" required>
                  {Object.entries(channels(t)).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {kind !== "close" && (
              <label>
                {t("下次跟进", "Next review")}
                <input type="date" name="next_on" min={row.advice.date} required defaultValue={day(1)} />
              </label>
            )}
            {kind === "promise" && (
              <>
                <label>
                  {t("承诺付款日", "Promised by")}
                  <input
                    type="date"
                    name="pay_by"
                    min={row.advice.date}
                    required
                    defaultValue={day(1)}
                  />
                </label>
                <label>
                  {t("承诺支付金额", "Amount promised")} · {row.currency}
                  <input
                    name="promised"
                    type="number"
                    required
                    step={10 ** -precision(row.currency)}
                    min={10 ** -precision(row.currency)}
                    max={row.collectible}
                    defaultValue={row.collectible}
                  />
                </label>
              </>
            )}
          </div>
          {kind === "promise" && (
            <p className="hint">
              {t(
                "仅核对本次可催收明细登记承诺后的实际回款。预收款抵扣另计。",
                "Only subsequent cash receipts on these overdue items count. Advance offsets are excluded.",
              )}
            </p>
          )}
          {open && kind !== "release" && (
            <p className="hint">
              {t(
                "如需修改付款承诺，请先核实并撤回原承诺。",
                "Review and withdraw the open promise before recording another.",
              )}
            </p>
          )}
          <label>
            {kind === "release"
              ? t("撤回依据", "Reason for withdrawal")
              : t("办理依据或反馈", "Evidence or response")}
            <textarea name="evidence" rows={2} required maxLength={300} />
          </label>
          {kind !== suggest && (
            <label>
              {t("改变建议的原因", "Why this action differs")}
              <input name="decision" required maxLength={300} />
            </label>
          )}
          <small className="hint">
            {t(
              "仅记录已发生的操作。系统不会代发消息。",
              "Log completed actions only. No message will be sent.",
            )}
          </small>
        </div>
        <FormFooter close={close} submit={t("保存记录", "Save record")} {...save} />
      </form>
    </Modal>
  )
}
