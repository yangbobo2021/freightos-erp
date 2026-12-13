// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { Plus, Trash2 } from "lucide-react"
import { useLang, useDebounced, queryString } from "../api"
import { money, precision, day } from "../labels"
import { amount, decimal, thousandths } from "../billing/data"
import { Flag, FormFooter, Modal, useSubmit, Load, Pager } from "../ui"
import { useClientData, usePortal } from "./runtime"
import type { Bill } from "./invoices"
import type { Listing } from "./listing"
import "../receipts/style.css"

type Selection = { bill: Bill; pay: string }
const choice = (b: Bill): Selection => ({ bill: b, pay: Number(b.balance) > 0 ? b.balance : "" })

function Send({ initial, close }: { initial?: Bill; close: () => void }) {
  const { t } = useLang(),
    { api, grant, notice, refresh } = usePortal(),
    go = useNavigate()
  const [selected, set] = useState<Selection[]>(initial ? [choice(initial)] : [])
  const [q, search] = useState(""),
    [p, change] = useState(1)
  const [picking, show] = useState(!initial)
  const [total, enter] = useState("")
  const currency = selected[0]?.bill.currency || ""
  const query = useDebounced(q)
  const response = useClientData<Listing<Bill>>(
    picking ? "bills?" + queryString({ q: query, currency, page: p }) : null,
  )
  const due = selected.reduce((acc, x) => acc + thousandths(x.pay), 0n)
  const digits = currency ? precision(currency) : 2
  const remaining = thousandths(total) - due
  const [preview, setPreview] = useState<{
    reference: string
    date: string
    filename: string
    sender: string
  } | null>(null)
  const send = useSubmit(async (form, key) => {
    if (!selected.length || remaining || due === 0n)
      throw Error(t("请核对账单分配与付款总额。", "Check selected bills and the payment total."))
    const f = form.get("file")
    if (!(f instanceof File) || !f.size) form.delete("file")
    else if (f.size > 8 * 1024 * 1024)
      throw Error(t("文件最大 8 MB。", "Files must be 8 MB or smaller."))
    if (!preview) {
      setPreview({
        reference: String(form.get("reference")),
        date: String(form.get("paid_on")),
        filename: f instanceof File ? f.name : "",
        sender: String(form.get("sender")),
      })
      return
    }
    form.set("currency", currency)
    form.set(
      "items",
      JSON.stringify(selected.map((x) => ({ delivery: x.bill.id, token: x.bill.token, amount: x.pay }))),
    )
    const d = await api<{ id: number }>("client/receipts", { key, data: form })
    notice(t("已提交，等待核实", "Submitted for review"))
    refresh()
    close()
    go("/client/receipts/" + d.id)
  })
  const candidates = response.data?.results.filter(
    (x) => x.state === "issued" && !selected.some((s) => s.bill.id === x.id),
  )
  const dateLimit = selected
    .map((x) => x.bill.issue_on)
    .sort()
    .at(-1)
  return (
    <Modal
      title={t("提交付款通知", "Submit payment notice")}
      size="wide"
      close={close}
      locked={send.busy}
    >
      <form onSubmit={send.run}>
        <div className="modal-body stack">
          <Flag>
            {t(
              "只提交已发生的付款信息，货代财务将独立核查银行到账。请遮盖凭据中与本次付款无关的内容。",
              "Report an actual transfer. Finance will independently verify receipt. Redact unrelated information on the proof.",
            )}
          </Flag>
          <div hidden={!!preview}>
            <div className="stack">
              <div className="if-ends">
                <b>
                  {t("账单分配", "Allocate to bills")} · {currency}
                </b>
                {selected.length < 100 && (
                  <button
                    type="button"
                    className="link"
                    onClick={() => {
                      show(!picking)
                      change(1)
                    }}
                  >
                    {picking ? t("收起", "Collapse") : t("添加账单", "Add bill")}
                  </button>
                )}
              </div>
              {picking && (
                <section className="rn-picker">
                  <input
                    type="search"
                    value={q}
                    placeholder={t("查找可选账单", "Find a bill")}
                    aria-label={t("查找可选账单", "Find a bill")}
                    onChange={(e) => {
                      search(e.target.value)
                      change(1)
                    }}
                  />
                  {!response.data ? (
                    <Load {...response} />
                  ) : (
                    <>
                      {!candidates?.length && (
                        <small>
                          {t("本页无其他可选账单。", "No other eligible bills on this page.")}
                        </small>
                      )}
                      {candidates?.map((x) => (
                        <button
                          type="button"
                          key={x.id}
                          onClick={() => {
                            set([...selected, choice(x)])
                            show(false)
                            search("")
                            change(1)
                          }}
                        >
                          <Plus size={16} />
                          <b>{x.reference}</b>
                          <span>
                            {t("未结", "Due")} {amount(x.balance, x.currency)}
                          </span>
                        </button>
                      ))}
                      {response.data.pages > 1 && (
                        <Pager page={p} total={response.data.count} limit={20} onPage={change} />
                      )}
                    </>
                  )}
                </section>
              )}
              {selected.map(({ bill: b, pay }, i) => (
                <div className="rn-line" key={b.id}>
                  <div>
                    <b>{b.reference}</b>
                    <small>
                      {t("未结", "Due")} {money(b.balance, b.currency)}
                    </small>
                  </div>
                  <input
                    aria-label={t("分配给 ", "Payment for ") + b.reference}
                    name={"part-" + i}
                    inputMode="decimal"
                    required
                    pattern="[0-9]+([.][0-9]{1,3})?"
                    maxLength={18}
                    value={pay}
                    onChange={(e) =>
                      set(selected.map((s, k) => (k === i ? { ...s, pay: e.target.value } : s)))
                    }
                  />
                  <button
                    type="button"
                    className="icon"
                    aria-label={t("移除 ", "Remove ") + b.reference}
                    onClick={() => set(selected.filter((_, index) => index !== i))}
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
              ))}
              {selected.some((x) => thousandths(x.pay) > thousandths(x.bill.balance)) && (
                <Flag>
                  {t(
                    "分配超过当前余额。若之前已核销，财务会核实是否对应已有流水。",
                    "Allocation exceeds the current balance. Finance will check for a prior entry.",
                  )}
                </Flag>
              )}
              <div className="form-grid">
                <label>
                  {t("付款总额", "Amount sent")} {currency}
                  <input
                    required
                    name="amount"
                    value={total}
                    maxLength={18}
                    inputMode="decimal"
                    pattern="[0-9]+([.][0-9]{1,3})?"
                    onChange={(e) => enter(e.target.value)}
                  />
                </label>
                <div className="rn-split">
                  <span>
                    {t("已分配", "Allocated")} · {decimal(due, digits)}
                  </span>
                  <b>
                    {t("差额", "Difference")} · {decimal(remaining, digits)}
                  </b>
                </div>
                <label>
                  {t("付款日", "Paid on")}
                  <input
                    required
                    type="date"
                    name="paid_on"
                    defaultValue={day()}
                    min={dateLimit}
                    max={day()}
                  />
                </label>
                <label>
                  {t("付款参考", "Payer reference")}
                  <input required name="reference" maxLength={100} />
                </label>
              </div>
              <label>
                {t("付款人", "Payer")}
                <input required name="sender" defaultValue={grant.customer} maxLength={160} />
              </label>
              <label>
                {t("付款凭据（可选）", "Proof of payment (optional)")}
                <input type="file" name="file" accept=".txt,.pdf,.csv,.xlsx,.png,.jpg,.jpeg" />
                <small>PDF · Excel · CSV · TXT · PNG · JPG · 8 MB</small>
              </label>
              <label>
                {t("说明", "Notes")}
                <textarea name="note" rows={2} maxLength={600} />
              </label>
            </div>
          </div>
          {preview && (
            <>
              <div className="if-ends">
                <b>{preview.sender}</b>
                <strong>{amount(total, currency)}</strong>
              </div>
              <div>
                {preview.date} · {preview.reference}
                <p>{preview.filename}</p>
              </div>
              <div className="if-lines">
                {selected.map((x) => (
                  <div key={x.bill.id} className="if-ends">
                    <b>{x.bill.reference}</b>
                    <span>{amount(x.pay, currency)}</span>
                  </div>
                ))}
              </div>
              <button
                className="link"
                type="button"
                disabled={send.busy}
                onClick={() => setPreview(null)}
              >
                {t("返回修改", "Edit")}
              </button>
            </>
          )}
        </div>
        <FormFooter
          close={close}
          busy={send.busy}
          error={send.error}
          submit={preview ? t("确认提交", "Submit") : t("核对通知", "Review notice")}
        />
      </form>
    </Modal>
  )
}

export function NoticeButton({ initial }: { initial?: Bill }) {
  const { t } = useLang(),
    { grant } = usePortal()
  const [open, set] = useState(false)
  if (!grant.permissions.includes("remit")) return null
  return (
    <>
      <button className="btn primary" onClick={() => set(true)}>
        {t("提交付款通知", "Submit payment notice")}
      </button>
      {open && <Send initial={initial} close={() => set(false)} />}
    </>
  )
}
