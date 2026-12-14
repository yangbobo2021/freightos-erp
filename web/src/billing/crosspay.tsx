// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { ArrowRightLeft } from "lucide-react"
import { useApp, useLang } from "../api"
import { day, precision, money } from "../labels"
import { Modal, FormFooter, Flag, useSubmit } from "../ui"
import { amount, decimal, thousandths, side, type Group } from "./data"
import "./crosspay.css"

type Pick = { id: number; version: number }
type Line = {
  charge: number
  version: number
  amount: string
  number: string
  item: string
  invoice: string
}
type Source = {
  group: Group
  reference?: string
  paidOn?: string
  disabled?: boolean
} & (
  | { lines: Line[]; bills?: Pick[]; order?: never }
  | { order: Pick & { number: string; amount: string }; lines?: never; bills?: never }
)
type Proof = Group & {
  amount: string
  bank_currency: string
  bank_amount: string
  rate: string
  reference: string
  paid_on: string
  terms: string
  evidence: string
  digest: string
  order: string
  items: (Line & { balance: string; bank_amount: string; job: string })[]
}
type Proposal = { proof: Proof; input: Record<string, unknown> }

export function CrossPay(props: Source) {
  const { t } = useLang()
  const [opened, open] = useState<Source>()
  const title = t("异币收付", "Cross-currency settlement")
  return (
    <>
      <button type="button" className="btn" disabled={props.disabled} onClick={() => open(props)}>
        <ArrowRightLeft size={15} /> {title}
      </button>
      {opened && <Review source={opened} title={title} close={() => open(undefined)} />}
    </>
  )
}

function Review({ source, title, close }: { source: Source; title: string; close: () => void }) {
  const { t } = useLang()
  const { api, geography, notice, refresh } = useApp()
  const navigate = useNavigate()
  const { group, order, bills, lines = [] } = source
  const c = group.currency
  const [proposal, show] = useState<Proposal>()
  const [bank, setBank] = useState("")
  const [values, change] = useState(() => lines.map((l) => l.amount))
  const invoice =
    order?.amount ??
    decimal(
      values.reduce((n, x) => n + thousandths(x), 0n),
      precision(c),
    )
  const choices = Object.keys(geography?.currencies || {}).filter((x) => x !== c)
  const proof = proposal?.proof
  const submit = useSubmit(async (form, key) => {
    if (proposal) {
      if (!form.has("checked")) throw Error(t("请先核对分摊。", "Please verify the allocation first."))
      const response = await api<{ id: number }>("remittances/exchange", {
        key,
        data: { ...proposal.input, digest: proposal.proof.digest, checked: true },
      })
      close()
      refresh()
      notice(t("已按银行实收付登记原币核销", "Bank transfer and settlement recorded"))
      navigate("/remittances/" + response.id)
      return
    }
    if (
      !order &&
      values.some((x, i) => !thousandths(x) || thousandths(x) > thousandths(lines[i].amount))
    )
      throw Error(t("请核对每行的原币核销金额。", "Check each settlement amount in the bill currency."))
    const selection = order
      ? { order: { id: order.id, version: order.version } }
      : {
          items: lines.map(({ charge, version }, i) => ({ charge, version, amount: values[i] })),
          ...(bills ? { bills } : {}),
        }
    const input = { ...Object.fromEntries(form), ...selection, currency: c, amount: invoice }
    const preview = await api<Proof>("remittances/exchange-preview", { key, data: input })
    show({ proof: preview, input })
  })
  const heading = t("原币核销", "Apply to bills")
  const bankTitle =
    group.direction === "AR" ? t("银行实收", "Bank receipt") : t("银行实付", "Bank payment")
  return (
    <Modal title={title} close={close} locked={submit.busy} size="large">
      <form
        onSubmit={(e) => {
          e.stopPropagation()
          void submit.run(e)
        }}
      >
        <div className="modal-body stack cross-payment">
          <div>
            <h3>{group.party}</h3>
            <small>
              {side(group.direction, t)} · {heading} · <b>{amount(invoice, c)}</b>{" "}
              {order && " · " + order.number}
            </small>
          </div>
          <div hidden={!!proof}>
            <fieldset disabled={!!proof || submit.busy} className="stack">
              {!order && !bills && (
                <div className="settle-items">
                  {lines.map((r, i) => (
                    <label key={r.charge}>
                      <span>
                        {r.invoice} · {r.item}
                        <small>
                          {r.number} · {t("未结", "Open")} {amount(r.amount, c)}
                        </small>
                      </span>
                      <input
                        aria-label={heading + " · " + r.number}
                        required
                        type="number"
                        min={10 ** -precision(c)}
                        step={10 ** -precision(c)}
                        max={r.amount}
                        value={values[i]}
                        onChange={(e) => change(values.map((v, j) => (i === j ? e.target.value : v)))}
                      />
                    </label>
                  ))}
                </div>
              )}
              <div className="form-grid">
                <label>
                  {t("银行币种", "Bank currency")}
                  <select
                    name="bank_currency"
                    value={bank}
                    onChange={(e) => setBank(e.target.value)}
                    required
                  >
                    <option value="">{t("按回单选择", "Select from bank advice")}</option>
                    {choices.map((x) => (
                      <option key={x} value={x}>
                        {x}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {bankTitle}
                  <input
                    key={bank}
                    name="bank_amount"
                    type="number"
                    disabled={!bank}
                    required
                    min={10 ** -precision(bank)}
                    step={10 ** -precision(bank)}
                  />
                </label>
                <label>
                  {t("收付日期", "Payment date")}
                  <input
                    type="date"
                    name="paid_on"
                    max={day()}
                    defaultValue={source.paidOn || day()}
                    required
                  />
                </label>
                <label>
                  {t("银行流水参考号", "Bank reference")}
                  <input name="reference" required maxLength={100} defaultValue={source.reference} />
                </label>
                <label>
                  {t("结算约定", "Settlement terms")}
                  <textarea
                    name="terms"
                    rows={2}
                    required
                    maxLength={300}
                    placeholder={t("双方确认的抵账金额及依据", "Agreed application and its basis")}
                  />
                </label>
                <label>
                  {t("银行凭据", "Bank evidence")}
                  <textarea
                    name="evidence"
                    rows={2}
                    required
                    maxLength={300}
                    placeholder={t("回单编号或归档位置", "Bank advice ID or archive location")}
                  />
                </label>
              </div>
              <small>
                {t(
                  "仅登记已发生的收付。请按银行回单填写实际金额，另行核对原账单抵扣额。",
                  "Record a completed transfer. Use the actual bank amount and verify the agreed bill amount separately.",
                )}
              </small>
            </fieldset>
          </div>
          {proof && (
            <>
              <div className="cross-summary">
                <div>
                  <small>{bankTitle}</small>
                  <h2>{amount(proof.bank_amount, proof.bank_currency)}</h2>
                </div>
                <div>
                  <small>{heading}</small>
                  <h2>{amount(proof.amount, c)}</h2>
                </div>
                <div>
                  <small>{t("两端金额折算比", "Implied rate")}</small>
                  <b>
                    1 {c} ≈ {proof.rate} {proof.bank_currency}
                  </b>
                </div>
              </div>
              <p>
                {proof.paid_on} · {proof.reference} · {proof.evidence}
                <br />
                {proof.terms}
              </p>
              <div className="table-wrap bill-intent bill-allocations">
                <table>
                  <thead>
                    <tr>
                      <th>{t("原单 / 费用", "Bill / Charge")}</th>
                      <th className="numeric">
                        {t("未结", "Open")} · {c}
                      </th>
                      <th className="numeric">
                        {t("抵账", "Applied")} · {c}
                      </th>
                      <th className="numeric">
                        {t("银行分摊", "Bank share")} · {bank}
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {proof.items.map((l) => (
                      <tr key={l.charge}>
                        <td>
                          {l.invoice} · {l.item}
                          <small>{[l.job, l.number].filter(Boolean).join(" · ")}</small>
                        </td>
                        <td className="numeric" data-col={t("未结", "Open") + " · " + c}>
                          {money(l.balance, c)}
                        </td>
                        <td className="numeric" data-col={t("抵账", "Applied") + " · " + c}>
                          {money(l.amount, c)}
                        </td>
                        <td
                          className="numeric strong"
                          data-col={t("银行分摊", "Bank share") + " · " + bank}
                        >
                          {money(l.bank_amount, bank)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Flag>
                {t(
                  "按核销金额等比分摊到银行币种最小单位，尾差先分给余数较大的行。如需更正，须整笔冲回。",
                  "Bank shares follow the applied amounts. Largest remainders receive leftover minor units first. Corrections require a full reversal.",
                )}
              </Flag>
              <label className="check">
                <input type="checkbox" name="checked" required />
                {t(
                  "已核对两端金额、凭据和每行分摊",
                  "I verified both amounts, the evidence and all allocations",
                )}
              </label>
              <div>
                <button
                  type="button"
                  disabled={submit.busy}
                  className="link"
                  onClick={() => show(undefined)}
                >
                  {t("返回修改", "Edit details")}
                </button>
              </div>
            </>
          )}
        </div>
        <FormFooter
          close={close}
          busy={submit.busy}
          error={submit.error}
          submit={
            proof ? t("确认异币核销", "Confirm settlement") : t("核对两端金额", "Review both amounts")
          }
        />
      </form>
    </Modal>
  )
}
