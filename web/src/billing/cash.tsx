// SPDX-FileCopyrightText: 2026 yangbobo2021
import { CrossPay } from "./crosspay"
import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { useApp, useLang } from "../api"
import { day, money, precision } from "../labels"
import { Flag, FormFooter, Modal, useSubmit } from "../ui"
import { amount, side, thousandths, decimal, type Group, type Summary } from "./data"

type Plan = Group & {
  amount: string
  total: string
  remaining: string
  items: {
    charge: number
    number: string
    version: number
    bill: string
    invoice: string
    shipment: string
    due_on: string
    due: string
    amount: string
    balance: string
    item: string
  }[]
}
type Close = { close: () => void }

export const compatible = (a: Group, b: Group) =>
  a.party === b.party && a.currency === b.currency && a.direction === b.direction

export function Cash({
  bills,
  close,
  request = false,
}: Close & { bills: Summary[]; request?: boolean }) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp(),
    navigate = useNavigate()
  const [plan, set] = useState<Plan>()
  const first = bills[0],
    c = first.currency
  const total = decimal(
    bills.reduce((n, x) => n + thousandths(x.balance), 0n),
    precision(c),
  )
  const [value, change] = useState(total)
  const [date, when] = useState(day())
  const [ref, reference] = useState("")
  const submit = useSubmit(async (form, key) => {
    const data = { bills: bills.map(({ id, version }) => ({ id, version })), amount: value }
    if (!plan) {
      const preview = await api<Plan>("remittances/suggest", { key, data })
      set(preview)
      return
    }
    if (request) {
      const result = await api<{ id: number }>("funds", {
        key,
        data: {
          ...data,
          kind: "payment",
          reason: form.get("reason"),
          evidence: form.get("evidence"),
          planned_on: date,
          items: plan.items
            .filter((x) => thousandths(x.amount) > 0n)
            .map(({ charge, version, amount }) => ({ charge, version, amount })),
        },
      })
      notice(t("已申请付款", "Payment requested"))
      close()
      refresh()
      navigate("/funds/" + result.id)
      return
    }
    if (!ref.trim()) throw Error(t("请提供银行流水参考号", "Enter a payment reference"))
    const result = await api<{ id: number }>("remittances", {
      key,
      data: {
        ...data,
        reference: ref,
        paid_on: date,
        items: plan.items
          .filter((x) => thousandths(x.amount) > 0n)
          .map(({ charge, version, amount }) => ({ charge, version, amount })),
      },
    })
    notice(t("已核销", "Payment applied"))
    close()
    refresh()
    navigate("/remittances/" + result.id)
  })
  return (
    <Modal
      title={request ? t("申请付款", "Request payment") : t("按账单核销", "Apply payment by bill")}
      close={close}
      size="large"
      locked={submit.busy}
    >
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <Flag>
            {first.party} · {side(first.direction, t)} · {bills.length} {t("张账单", "bills")} ·{" "}
            {t("未结", "Due")} {amount(total, c)}
          </Flag>
          <div className="form-grid">
            <label>
              {request ? t("申请金额", "Requested amount") : t("本次核销", "Amount to apply")} · {c}
              <input
                name="amount"
                required
                type="number"
                step={10 ** -precision(c)}
                min={10 ** -precision(c)}
                max={total}
                value={value}
                onChange={(e) => {
                  change(e.target.value)
                  set(undefined)
                }}
              />
            </label>
            <label>
              {request ? t("计划付款日", "Planned date") : t("收付日期", "Payment date")}
              <input
                type="date"
                name="paid_on"
                max={request ? undefined : day()}
                value={date}
                required
                onChange={(e) => when(e.target.value)}
              />
            </label>
            {request ? (
              <>
                <label>
                  {t("付款用途", "Purpose")}
                  <input name="reason" required={!!plan} maxLength={300} />
                </label>
                <label>
                  {t("申请依据", "Supporting reference")}
                  <input name="evidence" required={!!plan} maxLength={300} />
                </label>
              </>
            ) : (
              <label>
                {t("流水参考号", "Bank reference")}
                <input
                  name="reference"
                  maxLength={100}
                  required={!!plan}
                  value={ref}
                  onChange={(e) => reference(e.target.value)}
                />
              </label>
            )}
          </div>
          {!plan ? (
            <div className="bill-intent">
              {bills.map((x) => (
                <p key={x.id}>
                  <b>{x.reference}</b>
                  <span>
                    {x.due_on} · {money(x.balance, c)}
                  </span>
                </p>
              ))}
            </div>
          ) : (
            <div className="table-wrap bill-intent bill-allocations">
              <table>
                <thead>
                  <tr>
                    <th>{t("账单 / 到期", "Bill / Due")}</th>
                    <th>{t("单票 / 费用", "Job / Charge")}</th>
                    <th className="numeric">{t("应结", "Due")}</th>
                    <th className="numeric">{t("本次", "Apply")}</th>
                    <th className="numeric">{t("剩余", "Remaining")}</th>
                  </tr>
                </thead>
                <tbody>
                  {plan.items.map((l) => (
                    <tr key={l.charge}>
                      <td>
                        {l.invoice}
                        <div className="hint">{l.due_on}</div>
                      </td>
                      <td>
                        {l.shipment} · {l.item}
                        <div className="hint">{l.number}</div>
                      </td>
                      <td data-col={t("应结", "Due")} className="numeric">
                        {money(l.due, c)}
                      </td>
                      <td data-col={t("本次", "Apply")} className="numeric strong">
                        {money(l.amount, c)}
                      </td>
                      <td data-col={t("剩余", "Remaining")} className="numeric">
                        {money(l.balance, c)}
                      </td>
                    </tr>
                  ))}
                  <tr className="aggregate">
                    <td colSpan={2}>{c}</td>
                    <td data-col={t("应结", "Due")} className="numeric">
                      {money(plan.total, c)}
                    </td>
                    <td data-col={t("本次", "Apply")} className="numeric">
                      {money(plan.amount, c)}
                    </td>
                    <td data-col={t("剩余", "Remaining")} className="numeric">
                      {money(plan.remaining, c)}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          )}
          {!request && plan && (
            <div>
              <CrossPay
                group={first}
                disabled={submit.busy}
                paidOn={date}
                reference={ref}
                bills={bills.map(({ id, version }) => ({ id, version }))}
                lines={plan.items.filter((x) => thousandths(x.amount) > 0n)}
              />
            </div>
          )}
          <small>
            {request
              ? t(
                  "按到期日分配后送审。批准前不改变账单余额，系统不会转账。",
                  "Oldest due first. Submit for independent review. No money is transferred.",
                )
              : t(
                  "按原币抵扣较早到期的费用。银行币种不同时，核对分配后请选择「异币收付」。",
                  "Apply the bill currency amount to the oldest due items first. Choose Cross-currency settlement after review if the bank currency differs.",
                )}
          </small>
        </div>
        <FormFooter
          close={close}
          error={submit.error}
          busy={submit.busy}
          submit={
            plan
              ? request
                ? t("提交付款申请", "Submit request")
                : t("确认核销", "Confirm settlement")
              : t("核对分配", "Review allocations")
          }
        />
      </form>
    </Modal>
  )
}
