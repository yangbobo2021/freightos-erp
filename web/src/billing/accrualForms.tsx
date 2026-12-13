// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useApp, useLang, saveBlob } from "../api"
import { day, leads, precision } from "../labels"
import { Flag, FormFooter, Modal, useSubmit } from "../ui"
import type { Charge } from "../types"
import { amount, decimal, thousandths } from "./data"

export type Accrual = {
  id: number
  number: string
  version: number
  charge: number
  charge_number: string
  job: string
  shipment: number
  currency: string
  party: string
  item: string
  state: "open" | "cleared" | "released"
  actual_state: string
  service_on: string
  actor: string
  evidence: string
  due_on: string
  overdue: boolean
  amount: string
  estimate: string
  closed_on: string | null
  invoice: string
  closed_by: string
  actual: string | null
  variance: string | null
  reason: string
  contacts: { date: string; actor: string; due: string; evidence: string }[]
}
type Done = { close: () => void; done: () => void }

export function Accrue({ fees, close, done }: Done & { fees: Charge[] }) {
  const { t } = useLang(),
    { api, notice } = useApp()
  const [values, change] = useState(() => Object.fromEntries(fees.map((x) => [x.id, x.amount])))
  const save = useSubmit(async (form, key) => {
    const items = fees.map((x) => ({ charge: x.id, version: x.version, amount: values[x.id] }))
    await api("accruals", { key, data: { ...Object.fromEntries(form), items } })
    notice(t("已登记成本预提", "Accruals recorded"))
    done()
  })
  const totals = new Map<string, bigint>()
  fees.forEach((x) => totals.set(x.currency, (totals.get(x.currency) || 0n) + thousandths(values[x.id])))
  return (
    <Modal title={t("计提已发生成本", "Accrue services received")} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <Flag>
            {t(
              "仅登记服务已经发生、供应商尚未开单的费用。预提金额会更新原费用，实际账单入账后自动结清。",
              "Include only services received but not billed. The accrual updates the estimate and clears on posting the invoice.",
            )}
          </Flag>
          <div className="form-grid">
            <label>
              {t("服务日期", "Service date")}
              <input name="service_on" type="date" defaultValue={day()} max={day()} required />
            </label>
            <label>
              {t("预计收单日", "Invoice expected")}
              <input name="due_on" type="date" defaultValue={day(7)} required />
            </label>
          </div>
          <div className="settle-items">
            {fees.map((x) => (
              <label key={x.id}>
                <span>
                  {x.shipment_number} · {x.item}
                  <small>
                    {x.party} · {amount(x.amount, x.currency)}
                  </small>
                </span>
                <input
                  type="number"
                  min={10 ** -precision(x.currency)}
                  step={10 ** -precision(x.currency)}
                  required
                  aria-label={t("预提金额", "Accrued amount") + " " + x.number}
                  value={values[x.id]}
                  onChange={(e) => change({ ...values, [x.id]: e.target.value })}
                />
              </label>
            ))}
          </div>
          <div className="actions">
            {[...totals].map(([code, value]) => (
              <b key={code}>{amount(decimal(value, precision(code)), code)}</b>
            ))}
          </div>
          <label>
            {t("预提依据", "Service evidence")}
            <textarea
              name="evidence"
              placeholder={t("如签收回单和承运商确认价", "Delivery receipt and carrier confirmation")}
              maxLength={300}
              required
            />
          </label>
        </div>
        <FormFooter busy={save.busy} error={save.error} close={close} submit={t("确认计提", "Accrue")} />
      </form>
    </Modal>
  )
}

export function Follow({ records, close, done }: Done & { records: Accrual[] }) {
  const { t } = useLang(),
    { api, notice } = useApp()
  const [en, choose] = useState(t("zh", "en") === "en")
  const [due, setDue] = useState(day(3))
  const save = useSubmit(async (form, key) => {
    const items = records.map(({ id, version }) => ({ id, version }))
    await api("accruals/follow", { key, data: { ...Object.fromEntries(form), items } })
    notice(t("已记录催单", "Follow-up recorded"))
    done()
  })
  const party = records[0].party
  const list = records.map((x) => x.service_on + " · " + x.job + " · " + x.item).join("\n")
  const text = en
    ? "Dear " +
      party +
      ",\n\nPlease send the invoices for the following services by " +
      due +
      ". If already sent, please confirm your invoice reference and date.\n\n" +
      list +
      "\n\nThank you."
    : party +
      " 团队，您好！\n\n以下服务的账单尚待核对，烦请于 " +
      due +
      " 前提供账单。如已发送，请告知账单号和发送日期。\n\n" +
      list +
      "\n\n谢谢！"
  return (
    <Modal title={t("跟进供应商", "Request supplier invoices")} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <div className="actions">
            <div className="switcher">
              {["中文", "English"].map((v, i) => (
                <button
                  type="button"
                  key={v}
                  className={en === !!i ? "chosen" : ""}
                  onClick={() => choose(!!i)}
                >
                  {v}
                </button>
              ))}
            </div>
            <button
              className="btn"
              type="button"
              onClick={() =>
                saveBlob(
                  new Blob([text], { type: "text/plain;charset=utf-8" }),
                  records[0].number + ".txt",
                )
              }
            >
              {t("下载催单稿", "Download draft")}
            </button>
          </div>
          <textarea
            readOnly
            aria-label={t("催单稿", "Reminder text")}
            rows={9}
            value={text}
            onFocus={(e) => e.target.select()}
          />
          <small>
            {t(
              "草稿不包含内部预提金额。系统不会发送邮件，请实际联系后再登记。",
              "Excludes internal amounts. No email is sent. Log only after contact.",
            )}
          </small>
          <label>
            {t("下次跟进", "Next follow-up")}
            <input
              type="date"
              name="due_on"
              min={day()}
              required
              value={due}
              onChange={(e) => setDue(e.target.value)}
            />
          </label>
          <label>
            {t("联系凭据", "Contact evidence")}
            <input name="evidence" required maxLength={300} />
          </label>
        </div>
        <FormFooter
          busy={save.busy}
          error={save.error}
          close={close}
          submit={t("记录已联系", "Record contact")}
        />
      </form>
    </Modal>
  )
}

export function CostDetails({
  record: r,
  current,
  close,
  done,
}: Done & { record: Accrual; current: boolean }) {
  const { t } = useLang(),
    { api, workspace, notice } = useApp()
  const can = current && r.actual_state === "open" && leads.includes(workspace.role)
  const [ask, change] = useState(false)
  const save = useSubmit(async (form, key) => {
    if (!ask || !can) return
    await api("accruals/" + r.id + "/release", {
      key,
      version: r.version,
      data: Object.fromEntries(form),
    })
    notice(t("已撤回并还原费用预估", "Released and restored original estimate"))
    done()
  })
  return (
    <Modal title={r.number} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <h3>{r.party}</h3>
          <div>
            {r.job} · {r.item} · {r.charge_number}
          </div>
          <div className="bill-intent">
            <p>
              {t("原始预估", "Estimate")}
              <b>{amount(r.estimate, r.currency)}</b>
            </p>
            <p>
              {t("预提成本", "Accrued")}
              <b>{amount(r.amount, r.currency)}</b>
            </p>
            {r.actual && (
              <p>
                {t("实际成本", "Invoiced")}
                <b>{amount(r.actual, r.currency)}</b>
              </p>
            )}
            {r.variance && (
              <p>
                {t("实际与预提差额", "Variance")}
                <b>{amount(r.variance, r.currency)}</b>
              </p>
            )}
          </div>
          <p>
            {r.service_on} · {r.actor}
            <br />
            {r.evidence}
          </p>
          {r.contacts.map((v, i) => (
            <p key={i}>
              {v.date} · {v.actor} → {v.due}
              <br />
              {v.evidence}
            </p>
          ))}
          {r.closed_on && (
            <p>
              {r.closed_on} · {r.closed_by}
              <br />
              {r.invoice || r.reason}
            </p>
          )}
          {can && !ask && (
            <div>
              <button type="button" className="btn" onClick={() => change(true)}>
                {t("撤回预提", "Release accrual")}
              </button>
            </div>
          )}
          {ask && (
            <label>
              {t("撤回原因", "Reason for release")}
              <input name="reason" required maxLength={300} />
            </label>
          )}
        </div>
        {ask && (
          <FormFooter
            danger
            busy={save.busy}
            error={save.error}
            close={close}
            submit={t("撤回并还原预估", "Release and restore")}
          />
        )}
      </form>
    </Modal>
  )
}
