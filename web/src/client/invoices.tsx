// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useParams } from "react-router-dom"
import { ChevronRight, Printer, FileText } from "lucide-react"
import { useLang } from "../api"
import { money, timestamp } from "../labels"
import { states, amount } from "../billing/data"
import { type Vocabulary, nameOf } from "../movement"
import { NoticeButton } from "./remitform"
import { useClientData } from "./runtime"
import { PageTitle, Pages, Reset, SearchField, Views, type Listing, useFilters } from "./listing"
import { Action } from "./actions"
import { Load, Empty, Flag } from "../ui"
import { type InvoiceCopy, OriginalBill } from "./invoicecopy"

export type Bill = Pick<
  InvoiceCopy,
  "number" | "reference" | "currency" | "amount" | "issue_on" | "due_on" | "items" | "jobs"
> & {
  id: number
  version: number
  token: string
  state: string
  received: string | null
  at: string
  late: boolean
  paid: string
  credit: string
  current: string
  balance: string
}
export type ClientInvoice = Bill & {
  original: InvoiceCopy
  digest: string
  events: { sequence: number; day: string; event: string; delta: string }[]
  credits: {
    number: string
    reference: string
    date: string
    kind: string
    items: { sequence: number; amount: string; tax: string; after: string }[]
  }[]
  lines: { sequence: number; credit: string; current: string; paid: string; balance: string }[]
  contacts: { event: string; date: string; note: string; due: string | null }[]
}
const views: Vocabulary = {
  all: ["全部", "All"],
  unread: ["待签收", "Unconfirmed"],
  open: ["未结", "Open"],
  overdue: ["已逾期", "Overdue"],
  held: ["暂停", "On hold"],
  paid: ["已结清", "Settled"],
  void: ["已冲销", "Reversed"],
}
const events: Vocabulary = {
  payment: ["收款核销", "Receipt applied"],
  fx_payment: ["异币抵账", "Cross-currency settlement"],
  fx_reversal: ["异币抵账冲回", "Settlement reversed"],
  reversal: ["收款冲回", "Receipt reversed"],
  offset: ["预款抵扣", "Advance applied"],
  restore: ["抵扣冲回", "Advance restored"],
  delivered: ["签收账单", "Receipt confirmed"],
  disputed: ["提出异议", "Dispute raised"],
  resolved: ["货代答复", "Resolution"],
  reduce: ["折让", "Credit"],
  reverse: ["整单冲销", "Reversal"],
  replace: ["冲销重开", "Rebill"],
}

function Status({ bill: b }: { bill: Bill }) {
  const { t } = useLang()
  const ok = b.state === "issued"
  const paid = ok && !Number(b.balance)
  const held = ["held", "adjusting"].includes(b.state)
  return (
    <span className="if-status" data-warning={held || (ok && b.late)}>
      {paid
        ? t("已结清", "Settled")
        : ok && b.late
          ? t("已逾期", "Overdue")
          : ok && Number(b.paid)
            ? t("部分核销", "Part paid")
            : ok
              ? t("待结算", "Outstanding")
              : states(t)[b.state]}
    </span>
  )
}

export function CurrencyField() {
  const { t } = useLang(),
    { params, select } = useFilters()
  return (
    <form
      className="if-currency"
      onSubmit={(e) => {
        e.preventDefault()
        select(
          "currency",
          String(new FormData(e.currentTarget).get("currency") || "")
            .trim()
            .toUpperCase(),
        )
      }}
    >
      <input
        name="currency"
        aria-label={t("币种", "Currency")}
        maxLength={3}
        pattern="[a-zA-Z]{3}"
        placeholder={t("币种", "CCY")}
        key={params.get("currency")}
        defaultValue={params.get("currency") || ""}
        onChange={(e) => {
          if (!e.target.value) select("currency", "")
        }}
      />
      <button type="submit" className="btn">
        {t("筛选", "Filter")}
      </button>
      <Reset />
    </form>
  )
}

export function ClientBills() {
  const { t } = useLang(),
    { query } = useFilters()
  const { data, error, retry } = useClientData<Listing<Bill>>("bills" + query)
  return (
    <section className="portal-page">
      <PageTitle title={t("运费账单", "Freight bills")} />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField label={t("查找账单号或业务编号", "Find invoice or document number")} />
          <CurrencyField />
        </div>
        <Views views={views} counts={data?.counts} />
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {!data.count && <Empty action={<Reset />}>{t("暂无匹配的账单", "No matching bills")}</Empty>}
            {data.results.map((b) => (
              <Link key={b.id} className="if-row" to={"/client/bills/" + b.id + query}>
                <FileText size={20} />
                <div>
                  <b>{b.reference}</b>
                  <small>
                    {b.issue_on} · {b.jobs} {t("票", "jobs")} · {b.items} {t("项", "lines")}
                  </small>
                </div>
                <div>
                  <Status bill={b} />
                  <small>
                    {t("到期", "Due")} {b.due_on}
                  </small>
                </div>
                <div>
                  <small>
                    {b.received ? t("已签收", "Received") : t("待签收", "Unconfirmed")} ·{" "}
                    {t("未结", "Balance")}
                  </small>
                  <strong>{amount(b.balance, b.currency)}</strong>
                </div>
                <ChevronRight size={17} />
              </Link>
            ))}
            <Pages data={data} />
          </>
        )}
      </div>
      <small>
        {t(
          "仅列出已发布给你的账单。完整期间余额请核对对账单。",
          "Only bills shared with you are listed. Check the statement for the period balance.",
        )}
      </small>
    </section>
  )
}

function Balance({ bill: b }: { bill: ClientInvoice }) {
  const { t } = useLang()
  const moneyOf = (x: string) => money(x, b.currency)
  return (
    <section className="if-account">
      <header className="if-ends">
        <div>
          <small>
            {t("当前未结", "Outstanding")} · {b.currency}
          </small>
          <h2>{moneyOf(b.balance)}</h2>
          <span>
            {t("到期日", "Due")} {b.due_on}
          </span>
        </div>
        <div>
          <Status bill={b} />
          <small>
            {b.received
              ? t("已签收", "Received") + " · " + timestamp(b.received)
              : t("待签收", "Unconfirmed")}
          </small>
        </div>
      </header>
      <div className="if-totals">
        {[
          [t("原单", "Original"), b.amount],
          [t("冲减", "Credits"), b.credit],
          [t("更正后", "Adjusted"), b.current],
          [t("已核销", "Applied"), b.paid],
        ].map(([k, v]) => (
          <div key={k}>
            <small>{k}</small>
            <b>{moneyOf(v)}</b>
          </div>
        ))}
      </div>
    </section>
  )
}

function Activity({ bill: b }: { bill: ClientInvoice }) {
  const { t } = useLang()
  const moneyOf = (x: string) => money(x, b.currency)
  if (!b.events.length && !b.credits.length) return null
  return (
    <section className="if-paper">
      <div className="if-ends">
        <h2>{t("更正与核销", "Credits & allocations")}</h2>
        <b>{b.currency}</b>
      </div>
      <div className="if-lines">
        {b.credits.map((c) => (
          <div key={c.number}>
            <b>
              {c.date} · {nameOf(t, events, c.kind)} · {c.reference}
            </b>
            {c.items.map((l) => (
              <div key={l.sequence} className="if-ends">
                <span>
                  #{l.sequence} · {t("冲减", "Credit")} {moneyOf(l.amount)} · {t("含税额", "Tax")}{" "}
                  {moneyOf(l.tax)}
                </span>
                <span>
                  {t("更正后", "Adjusted")} {moneyOf(l.after)}
                </span>
              </div>
            ))}
          </div>
        ))}
        {b.events.map((e, i) => (
          <div key={i} className="if-ends">
            <span>
              {e.day} · #{e.sequence} · {nameOf(t, events, e.event)}
            </span>
            <b>{moneyOf(e.delta)}</b>
          </div>
        ))}
      </div>
      <h3>{t("各项未结", "Outstanding per line")}</h3>
      {b.lines.map((x, i) => (
        <div key={x.sequence} className="if-ends">
          <span>
            #{x.sequence} · {b.original.lines[i]?.item}
          </span>
          <b>{moneyOf(x.balance)}</b>
        </div>
      ))}
    </section>
  )
}

export function InvoiceDetail() {
  const { t } = useLang(),
    { id } = useParams(),
    path = "bills/" + id
  const { data: b, error, retry } = useClientData<ClientInvoice>(path)
  if (!b) return <Load error={error} retry={retry} />
  const ready = b.state === "issued" && Number(b.balance) > 0
  return (
    <section className="portal-page if-document">
      <PageTitle
        title={b.reference}
        back={["/client/bills", t("运费账单", "Freight bills")]}
        actions={
          <>
            <button type="button" className="btn" onClick={() => window.print()}>
              <Printer size={16} />
              {t("打印", "Print")}
            </button>
            {b.state === "issued" && <NoticeButton initial={b} />}
            {ready && (
              <Action
                title={t("提出异议", "Dispute bill")}
                path={path}
                values={{ action: "disputed", token: b.token }}
                danger
                label={t("需要核实的费用和原因", "Disputed charges and reasons")}
                version={b.version}
                help={t(
                  "提交后整单暂停核销，由货代财务跟进。",
                  "This puts the entire bill on hold for finance review.",
                )}
              />
            )}
            {!b.received && (
              <Action
                title={t("签收账单", "Confirm receipt")}
                path={path}
                values={{ action: "delivered", token: b.token }}
                optional
                label={t("签收备注", "Receipt note")}
                version={b.version}
                style="btn primary"
                help={t(
                  "签收仅确认收到此版账单，仍可反馈异议。",
                  "Confirm receipt of this edition. You can still raise a dispute.",
                )}
              />
            )}
          </>
        }
      />
      <Balance bill={b} />
      {b.state === "held" && (
        <Flag danger>
          {t("异议处理中，核销暂停。", "Settlement is paused pending dispute resolution.")}
        </Flag>
      )}
      {b.state === "void" && (
        <Flag danger>
          {t("原单已冲销，请勿按原单付款。", "Reversed. Do not pay against the original.")}
        </Flag>
      )}
      {b.contacts.length > 0 && (
        <section className="if-paper">
          <h2>{t("我的往来", "Correspondence")}</h2>
          {b.contacts.map((c, i) => (
            <div key={i}>
              <b>{nameOf(t, events, c.event)}</b> · {c.date}
              {c.due && (
                <small>
                  {t("跟进期限", "Follow up by")} {c.due}
                </small>
              )}
              {c.note && <p>{c.note}</p>}
            </div>
          ))}
        </section>
      )}
      <Activity bill={b} />
      <OriginalBill body={b.original} />
      <small>
        {t("发布", "Published")} {timestamp(b.at)} · SHA-256 · {b.digest}
      </small>
    </section>
  )
}
