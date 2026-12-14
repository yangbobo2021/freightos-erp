// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useLang, useApp } from "../api"
import { day } from "../labels"
import { amount } from "../billing/data"
import { FormFooter, Modal, useSubmit, Flag } from "../ui"
import type { Found, Review } from "./data"

export type Vote = { mode: "posted" | "returned" } | { mode: "linked"; receipt: Found }
export function Decision({
  record: a,
  vote: v,
  close,
}: {
  record: Review
  vote: Vote
  close: () => void
}) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp()
  const create = v.mode === "posted",
    reject = v.mode === "returned"
  const ref = v.mode === "linked" ? v.receipt.reference : ""
  const [bank, enter] = useState(ref),
    [date, setDate] = useState(v.mode === "linked" ? v.receipt.paid_on : day())
  const extra = create && a.plan.duplicate_check
  const reason =
    !reject && (extra || date !== a.paid_on || bank.toLowerCase() !== a.reference.toLowerCase())
  const title = reject
    ? t("退回通知", "Return notice")
    : create
      ? t("登记实际到账", "Post verified receipt")
      : t("关联已有收款", "Link existing receipt")
  const save = useSubmit(async (form, key) => {
    await api("receipts/" + a.id + "/decide", {
      version: a.version,
      key,
      data: {
        ...Object.fromEntries(form),
        action: v.mode,
        digest: a.plan.digest,
        receipt: v.mode === "linked" ? v.receipt.id : undefined,
        distinct: form.get("distinct") === "on",
      },
    })
    refresh()
    close()
    notice(title + " · " + a.number)
  })
  return (
    <Modal title={title} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <div>
            <strong>
              {a.company} · {amount(a.amount, a.currency)}
            </strong>
            <p>
              {t("客户报付", "Payer notice")} · {a.paid_on} · {a.reference}
            </p>
          </div>
          {!reject && (
            <Flag>
              {create
                ? t(
                    "请根据独立的银行到账记录填写。确认后登记收款并核销所列费用。",
                    "Use independent bank records. Confirming posts a receipt to the listed charges.",
                  )
                : t(
                    "将通知关联到已核销的流水，余额保持不变。",
                    "Link to the existing transfer. No balance changes.",
                  )}
            </Flag>
          )}
          {v.mode === "linked" && (
            <div>
              <b>{v.receipt.number}</b> · {date} · {ref}
            </div>
          )}
          {create && (
            <>
              <div className="form-grid">
                <label>
                  {t("银行到账日", "Value date")}
                  <input
                    name="paid_on"
                    value={date}
                    onChange={(e) => setDate(e.target.value)}
                    required
                    type="date"
                    max={day()}
                  />
                </label>
                <label>
                  {t("银行流水参考", "Bank reference")}
                  <input
                    name="reference"
                    value={bank}
                    onChange={(e) => enter(e.target.value)}
                    maxLength={100}
                    required
                  />
                </label>
              </div>
              {extra && (
                <label className="rn-check">
                  <input type="checkbox" required name="distinct" />
                  {t(
                    "已核对相近流水，确认为另一笔独立到账。",
                    "I checked the similar entries and verified a separate receipt.",
                  )}
                </label>
              )}
              <div className="rn-confirm">
                {a.plan.bills.map((b) => (
                  <p key={b.bill}>
                    <span>{b.invoice}</span>
                    <b>{amount(b.amount, a.currency)}</b>
                  </p>
                ))}
              </div>
            </>
          )}
          {reason && (
            <label>
              {t("参考差异或重复风险的核实依据", "Reference differences or duplicate checks")}
              <textarea required name="difference" maxLength={300} rows={2} />
            </label>
          )}
          <label>
            {t("核实依据（内部）", "Internal evidence")}
            <textarea name="evidence" required maxLength={300} rows={2} />
          </label>
          <label>
            {a.channel === "inbox"
              ? reject
                ? t("退回原因（内部）", "Internal return reason")
                : t("内部补充（可选）", "Internal note (optional)")
              : reject
                ? t("退回原因（客户可见）", "Reason for the customer")
                : t("回复客户（可选）", "Reply to customer (optional)")}
            <textarea name="reply" maxLength={600} rows={3} required={reject} />
          </label>
        </div>
        <FormFooter
          submit={
            reject
              ? t("确认退回", "Return")
              : create
                ? t("确认到账并核销", "Confirm & apply")
                : t("确认关联", "Confirm link")
          }
          close={close}
          busy={save.busy}
          error={save.error}
          danger={reject}
        />
      </form>
    </Modal>
  )
}
