// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { useApp, useLang, useQuery } from "../api"
import { day, precision } from "../labels"
import { Flag, Modal, FormFooter, useSubmit } from "../ui"
import type { Shipment } from "../types"
import { ShipmentField } from "../editor"
import { amount } from "../billing/data"
import { choices, purpose, type Order, type Action } from "./model"

type Close = { close: () => void }
export function Fields({ currency, max }: { currency: string; max?: string }) {
  const { t } = useLang()
  const step = 10 ** -precision(currency)
  return (
    <>
      <div className="form-grid">
        <label>
          {t("申请金额", "Requested amount")} · {currency}
          <input
            type="number"
            min={step}
            step={step}
            max={max}
            name="amount"
            defaultValue={max}
            required
          />
        </label>
        <label>
          {t("计划收付日", "Planned date")}
          <input type="date" name="planned_on" required defaultValue={day()} />
        </label>
      </div>
      <label>
        {t("用途", "Purpose")}
        <input name="reason" required maxLength={300} />
      </label>
      <label>
        {t("申请依据", "Supporting reference")}
        <input name="evidence" maxLength={300} required />
      </label>
    </>
  )
}
export function Advance({ initial, close }: Close & { initial: number | null }) {
  const { t } = useLang(),
    { api, refresh, geography, workspace, notice } = useApp(),
    navigate = useNavigate()
  const [shipment, set] = useState(initial)
  const [currency, unit] = useState(workspace.base_currency)
  const [side, change] = useState("AP")
  const job = useQuery<Shipment>(shipment ? "shipments/" + shipment : null)
  const [party, to] = useState("")
  const save = useSubmit(async (form, key) => {
    if (!shipment) throw Error(t("请先选择单票", "Choose a shipment"))
    const response = await api<Order>("funds", {
      key,
      data: { ...Object.fromEntries(form), kind: "advance", shipment, direction: side, currency },
    })
    notice(t("已提交预款申请", "Advance submitted"))
    close()
    refresh()
    navigate("/funds/" + response.id)
  })
  return (
    <Modal title={t("申请预收预付", "Request advance")} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <div className="actions">
            <div className="switcher">
              {["AP", "AR"].map((v, i) => (
                <button
                  type="button"
                  key={v}
                  className={v === side ? "chosen" : ""}
                  onClick={() => {
                    change(v)
                    to("")
                  }}
                >
                  {i ? t("客户预收", "Customer deposit") : t("供应商预付", "Prepayment")}
                </button>
              ))}
            </div>
          </div>
          <ShipmentField
            value={shipment}
            update={(s) => {
              set(s)
              to("")
            }}
          />
          <div className="form-grid">
            <label>
              {side === "AR" ? t("付款客户", "Customer") : t("收款供应商", "Supplier")}
              <input
                name="party"
                maxLength={160}
                required
                value={party}
                onChange={(e) => to(e.target.value)}
              />
              {side === "AR" && job.data && (
                <button type="button" className="link" onClick={() => to(job.data!.customer_name)}>
                  {t("使用本票客户", "Use customer")} · {job.data.customer_name}
                </button>
              )}
            </label>
            <label>
              {t("币种", "Currency")}
              <select name="currency" value={currency} onChange={(e) => unit(e.target.value)}>
                {Object.keys(geography?.currencies || { [currency]: true }).map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            </label>
          </div>
          <Fields currency={currency} />
          <small>
            {t(
              "抵扣时核对单票、往来单位全称、币种与收付方向。批复后还需登记银行凭据。",
              "Apply only to this job, exact party, direction and currency. Record bank evidence separately after approval.",
            )}
          </small>
        </div>
        <FormFooter
          busy={save.busy}
          error={save.error}
          close={close}
          submit={t("提交申请", "Submit for review")}
        />
      </form>
    </Modal>
  )
}
export function Decision({ o, action, close }: Close & { o: Order; action: Action }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp(),
    navigate = useNavigate()
  const review = ["approve", "reject"].includes(action)
  const label = choices(t)[action]
  const save = useSubmit(async (form, key) => {
    const result = await api<Order>("funds/" + o.id + "/" + (review ? "decide" : action), {
      key,
      version: o.version,
      data: { ...Object.fromEntries(form), ...(review ? { approve: action === "approve" } : {}) },
    })
    notice(t("已保存", "Saved"))
    refresh()
    close()
    if (action === "refund") navigate("/funds/" + result.id)
  })
  return (
    <Modal title={label} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <div>
            <h3>{o.party}</h3>
            <p>
              {purpose(o, t)} · {o.number} ·{" "}
              {amount(action === "refund" ? o.remaining : o.amount, o.currency)}
            </p>
          </div>
          {action === "record" ? (
            <>
              <Flag>
                {t(
                  "仅登记已发生的收付款。请核对实际金额和流水，不会向银行发送指令。",
                  "Record completed transfers only. Check the amount and bank reference. No instructions are sent.",
                )}
              </Flag>
              <div className="form-grid">
                <label>
                  {t("实际收付日", "Transfer date")}
                  <input type="date" max={day()} required name="paid_on" defaultValue={day()} />
                </label>
                <label>
                  {t("实际金额", "Actual amount")} · {o.currency}
                  <input
                    type="number"
                    step={10 ** -precision(o.currency)}
                    min={10 ** -precision(o.currency)}
                    required
                    name="amount"
                  />
                </label>
              </div>
              <label>
                {t("流水参考号", "Bank reference")}
                <input name="reference" maxLength={100} required />
              </label>
              <label>
                {t("收付凭据", "Transfer evidence")}
                <input name="evidence" maxLength={300} required />
              </label>
            </>
          ) : action === "refund" ? (
            <>
              <Flag>
                {t(
                  "待退回期间暂停使用原预款，复核后需登记反向收付。",
                  "This places the advance on hold until the refund is recorded or cancelled.",
                )}
              </Flag>
              <Fields currency={o.currency} max={o.remaining} />
            </>
          ) : (
            <>
              {action === "approve" && (
                <Flag>
                  {t(
                    "批准后仍需经办人按实际流水登记。",
                    "Approval requires a separate proof of transfer.",
                  )}
                </Flag>
              )}
              <label>
                {review ? t("复核意见", "Decision rationale") : t("撤回原因", "Reason for withdrawal")}
                <textarea name={review ? "opinion" : "reason"} maxLength={300} required />
              </label>
            </>
          )}
        </div>
        <FormFooter
          busy={save.busy}
          close={close}
          error={save.error}
          danger={["reject", "cancel"].includes(action)}
          submit={label}
        />
      </form>
    </Modal>
  )
}
