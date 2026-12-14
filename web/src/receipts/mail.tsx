// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useRef, useLayoutEffect } from "react"
import { useNavigate } from "react-router-dom"
import { ArrowRight, LoaderCircle, Plus, X } from "lucide-react"
import { useLang, useApp } from "../api"
import { Modal, Flag, useSubmit } from "../ui"
import { amount } from "../billing/data"
import type { MailReading, ReviewMail, ReviewedMail, MailSplit } from "./data"
import { Marks, Warnings, Proposal, names, sectionName } from "./traces"
import "./mail.css"

function milli(value: string) {
  if (!/^\d{1,16}(?:\.\d{1,3})?$/.test(value)) return null
  const [a, b = ""] = value.split(".")
  return BigInt(a + b.padEnd(3, "0"))
}
function summary(rows: MailSplit[]) {
  let sum = 0n
  for (const r of rows) {
    const n = milli(r.amount)
    if (n === null || n === 0n) return null
    sum += n
  }
  return sum
}
const asText = (n: bigint) => String(n / 1000n) + "." + String(n % 1000n).padStart(3, "0")

function Findings({ source: s }: { source: MailReading }) {
  const { t } = useLang()
  return (
    <div className="rm-findings">
      <Warnings codes={s.warnings} />
      <Marks marks={s.marks} sections={s.sections.map((x) => x.name)} />
      <details>
        <summary>
          {t("核对提取全文", "Full extracted text")} · {s.filename}
        </summary>
        <div className="rm-scroll">
          {s.sections.map((x, i) => (
            <div key={i}>
              <b>{sectionName(t, x.name)}</b>
              <pre>{x.text || t("此处未读到文字", "No text extracted")}</pre>
            </div>
          ))}
        </div>
      </details>
    </div>
  )
}

function Edit({ data: d, change }: { data: ReviewMail; change: (next: ReviewMail) => void }) {
  const { t } = useLang(),
    labels = names(t)
  const update = (part: Partial<ReviewMail>) => change({ ...d, ...part })
  const replace = (index: number, part: Partial<MailSplit>) =>
    update({ items: d.items.map((r, i) => (i === index ? { ...r, ...part } : r)) })
  const sum = summary(d.items)
  const reported = milli(d.amount)
  return (
    <>
      <div className="rm-grid">
        <label>
          {labels.sender}
          <input
            name="sender"
            maxLength={160}
            value={d.sender}
            required
            onChange={(e) => update({ sender: e.target.value })}
          />
        </label>
        <label>
          {t("客户编号（同号时填写）", "Customer code (if ambiguous)")}
          <input
            name="customer"
            maxLength={40}
            value={d.customer}
            onChange={(e) => update({ customer: e.target.value })}
          />
        </label>
        <label>
          {labels.reference}
          <input
            name="reference"
            maxLength={100}
            value={d.reference}
            required
            onChange={(e) => update({ reference: e.target.value })}
          />
        </label>
        <label>
          {labels.paid_on}
          <input
            name="paid_on"
            type="date"
            value={d.paid_on}
            required
            onChange={(e) => update({ paid_on: e.target.value })}
          />
        </label>
        <label>
          {labels.currency}
          <input
            name="currency"
            maxLength={3}
            pattern="[A-Z]{3}"
            value={d.currency}
            required
            onChange={(e) => update({ currency: e.target.value.toUpperCase() })}
          />
        </label>
        <label>
          {labels.amount}
          <input
            name="amount"
            inputMode="decimal"
            maxLength={20}
            value={d.amount}
            required
            onChange={(e) => update({ amount: e.target.value })}
          />
        </label>
      </div>
      <div className="rm-splits">
        <div className="rm-counterparty">
          <b>
            {labels.items} · {d.items.length}
          </b>
          <button
            className="link"
            type="button"
            disabled={d.items.length >= 100}
            onClick={() => update({ items: [...d.items, { reference: "", amount: "" }] })}
          >
            <Plus size={15} />
            {t("加一张", "Add bill")}
          </button>
        </div>
        {d.items.map((r, i) => (
          <div key={i} className="rm-split">
            <label>
              {t("账单号", "Bill reference") + " " + (i + 1)}
              <input
                name={"invoice-" + i}
                value={r.reference}
                required
                maxLength={100}
                onChange={(e) => replace(i, { reference: e.target.value })}
              />
            </label>
            <label>
              {t("指定金额", "Allocation") + " " + (i + 1)}
              <input
                name={"allocation-" + i}
                value={r.amount}
                inputMode="decimal"
                maxLength={20}
                required
                onChange={(e) => replace(i, { amount: e.target.value })}
              />
            </label>
            <button
              type="button"
              className="icon"
              disabled={d.items.length === 1}
              aria-label={t("移除账单 ", "Remove bill ") + (i + 1)}
              onClick={() => update({ items: d.items.filter((_, n) => n !== i) })}
            >
              <X size={16} />
            </button>
          </div>
        ))}
        <span className="rm-sum" aria-live="polite" data-ok={sum !== null && reported === sum}>
          {sum === null
            ? t("请核对每行正数金额", "Enter a positive amount for each row")
            : t("分配合计", "Allocated") + " · " + amount(asText(sum), d.currency)}
          {sum !== null &&
            reported !== null &&
            sum !== reported &&
            " · " + t("与报付总额不符", "Differs from reported total")}
        </span>
      </div>
      <label>
        {t("来件核对依据", "Review evidence")}
        <input
          name="evidence"
          required
          value={d.evidence}
          onChange={(e) => update({ evidence: e.target.value })}
          maxLength={300}
          placeholder={t("核对来源，注明更正或取舍原因", "Name the source and explain any corrections")}
        />
      </label>
      <label>
        {t("内部备注（可选）", "Internal note (optional)")}
        <input
          name="note"
          maxLength={600}
          value={d.note}
          onChange={(e) => update({ note: e.target.value })}
        />
      </label>
    </>
  )
}

function selection(next: MailReading): ReviewMail {
  return {
    ...next.suggested,
    items: next.suggested.items.length ? next.suggested.items : [{ reference: "", amount: "" }],
    note: "",
    evidence: "",
  }
}
type Routed = { file?: File; source: MailReading; routing: Record<string, string>; back: () => void }
export default function NewPayment({
  initial = "",
  close,
  routed,
}: {
  initial?: string
  close: () => void
  routed?: Routed
}) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp(),
    navigate = useNavigate()
  const [text, write] = useState(initial),
    [file, select] = useState<File | undefined>(routed?.file)
  const [source, read] = useState<MailReading | undefined>(routed?.source),
    [data, change] = useState<ReviewMail | undefined>(() =>
      routed ? selection(routed.source) : undefined,
    ),
    [review, show] = useState<ReviewedMail>()
  const [confirmed, confirm] = useState(false)
  const stage = review ? 2 : source ? 1 : 0
  const steps = [
    t("来件原文", "Source"),
    t("核对提取内容", "Check readings"),
    t("确认报付", "Review advice"),
  ]
  const step = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    step.current?.focus({ preventScroll: true })
    step.current?.closest("dialog")?.scrollTo(0, 0)
  }, [stage])
  const excessive = !file && Array.from(text).length > 60000
  const send = useSubmit(async (_, key) => {
    if (excessive) return
    // Multipart encoders convert pasted LF to CRLF. Keep the original text in JSON.
    const values: Record<string, string> = {}
    const payload = () => {
      if (!file) return { ...values, body: text }
      const body = new FormData()
      body.append("file", file)
      for (const [name, value] of Object.entries(values)) body.append(name, value)
      return body
    }
    if (!source || !data) {
      const next = await api<MailReading>("receipts/extract", { data: payload() })
      change(selection(next))
      read(next)
      return
    }
    values.selection = JSON.stringify(data)
    if (!review) {
      const next = await api<ReviewedMail>("receipts/assess", { data: payload() })
      show(next)
      confirm(false)
      return
    }
    if (!confirmed) return
    if (routed) Object.assign(values, routed.routing)
    values.signature = review.signature
    values.checked = "true"
    const saved = await api<{ id: number }>("receipts/register", { key, data: payload() })
    close()
    refresh()
    notice(
      t(
        "已登记客户报付，等待财务核实到账",
        "Payment advice recorded. Verify the bank receipt separately.",
      ),
    )
    navigate("/receipts/" + saved.id)
  })
  const next = [
    t("读取原件", "Read source"),
    t("核对分配", "Review allocations"),
    t("登记待核通知", "Record for review"),
  ][stage]
  const ready =
    stage === 0
      ? Boolean(file || (text.trim() && !excessive))
      : stage === 1 && data
        ? Boolean(data.evidence.trim()) &&
          !!milli(data.amount) &&
          summary(data.items) === milli(data.amount)
        : confirmed
  return (
    <Modal
      size="large rm-mail"
      title={t("核对付款来件", "Review payment advice")}
      close={close}
      locked={send.busy}
    >
      <form onSubmit={send.run}>
        <div className="modal-body rm-body" inert={send.busy} aria-busy={send.busy}>
          <div ref={step} tabIndex={-1} className="rm-steps">
            {steps.map((label, i) => (
              <span key={i} aria-current={stage === i ? "step" : undefined}>
                {i + 1} · {label}
              </span>
            ))}
          </div>
          {review ? (
            <>
              <Proposal plan={review.plan} />
              <Flag>
                {t(
                  "本次只登记内部待核。账单余额保持不变，未向客户发信或登记银行收款。",
                  "This creates an internal notice. Balances stay unchanged. No messages or payments will be sent or posted.",
                )}
              </Flag>
              <label className="check">
                <input
                  required
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => confirm(e.target.checked)}
                />
                {t(
                  "已核对原件、客户、币种及每张账单的指定金额。",
                  "I verified the source, account, currency and allocation for every bill.",
                )}
              </label>
            </>
          ) : source && data ? (
            <>
              <Findings source={source} />
              <Edit data={data} change={change} />
            </>
          ) : (
            <>
              <p>
                {t(
                  "核对来自客户的付款明细。支持粘贴正文或上传一份 EML、PDF、XLSX、CSV 或 TXT，最多 8 MB。",
                  "Review payer instructions. Paste text or upload one EML, PDF, XLSX, CSV or TXT up to 8 MB.",
                )}
              </p>
              <label>
                {file ? t("替换原件", "Replace source") : t("付款原件", "Source file")}
                <input
                  type="file"
                  key={file ? "selected" : "empty"}
                  name="file"
                  accept=".eml,.pdf,.txt,.xlsx,.csv"
                  disabled={!!text.trim() && !file}
                  onChange={(e) => select(e.target.files?.[0])}
                />
              </label>
              {file && (
                <div className="rm-counterparty">
                  <b>{file.name}</b>
                  <button type="button" className="link" onClick={() => select(undefined)}>
                    {t("移除原件", "Remove source")}
                  </button>
                </div>
              )}
              {excessive && (
                <Flag danger>
                  {t(
                    "原文超过六万字，请缩短后核对。",
                    "The message exceeds 60,000 characters. Shorten it to continue.",
                  )}
                </Flag>
              )}
              {!file && (
                <label>
                  {t("客户付款原文", "Customer message")}
                  <textarea
                    name="body"
                    rows={9}
                    aria-invalid={excessive}
                    value={text}
                    onChange={(e) => write(e.target.value)}
                    placeholder={t(
                      "付款人：明川贸易\n付款参考：TR-1512\n付款日期：2026-12-15\n付款金额：USD 980.50\n账单 INV-41 500.00\n账单 INV-42 480.50",
                      "Payer: Cape Trading\nPayment ref: TR-1512\nPaid on: 2026-12-15\nTotal: USD 980.50\nInvoice INV-41 500.00\nInvoice INV-42 480.50",
                    )}
                  />
                </label>
              )}
              <small>
                {t(
                  "在本机构读取。提议需经财务确认，客户报付不代表银行到账。",
                  "Read locally. Finance must verify the proposal and confirm bank receipt separately.",
                )}
              </small>
            </>
          )}
        </div>
        <footer className="form-footer">
          {send.error && <Flag danger>{send.error}</Flag>}
          <div className="actions">
            <button
              className="btn"
              disabled={send.busy}
              type="button"
              onClick={() =>
                review ? show(undefined) : routed ? routed.back() : source ? read(undefined) : close()
              }
            >
              {stage ? t("上一步", "Back") : t("取消", "Cancel")}
            </button>
            <button className="btn primary" type="submit" disabled={send.busy || !ready}>
              {send.busy ? <LoaderCircle size={15} className="spin" /> : <ArrowRight size={15} />}
              {next}
            </button>
          </div>
        </footer>
      </form>
    </Modal>
  )
}
