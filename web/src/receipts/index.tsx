// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useParams } from "react-router-dom"
import { ChevronRight, Search, FilePlus2 } from "lucide-react"
import { useLang, useApp, useQuery, queryString } from "../api"
import { timestamp, finance, money } from "../labels"
import { useLedgerQuery } from "../billing/filter"
import { amount } from "../billing/data"
import { LedgerNav } from "../ledgerNav"
import { Heading, Pager, Load, Empty, Flag, DetailList, DownloadButton } from "../ui"
import { nameOf } from "../movement"
import type { Page } from "../types"
import { type Inbox, type Review, statuses, blocks } from "./data"
import { Decision, type Vote } from "./decision"
import NewPayment from "./mail"
import { CaptureRecord } from "./traces"
import "./style.css"

function Queue() {
  const { t } = useLang(),
    { workspace } = useApp()
  const [add, show] = useState(false)
  const { q, query, page, filter, params } = useLedgerQuery()
  const view = params.get("view") || "pending"
  const result = useQuery<Page<Inbox>>(
    "receipts?" +
      queryString({
        page,
        q: query,
        view: view === "all" ? "" : view,
        bill: params.get("bill"),
        customer: params.get("customer"),
      }),
  )
  const choices = [
    ["pending", t("待核实", "Pending")],
    ["done", t("已核对流水", "Matched")],
    ["reversed", t("有冲回", "Reversals")],
    ["closed", t("退回与撤回", "Closed")],
    ["all", t("全部", "All")],
  ]
  return (
    <>
      <Heading
        title={t("到账核实", "Receipt matching")}
        actions={
          finance.includes(workspace.role) && (
            <button className="btn primary" type="button" onClick={() => show(true)}>
              <FilePlus2 size={16} />
              {t("读取付款来件", "Read payment advice")}
            </button>
          )
        }
        subtitle={t(
          "对照客户付款通知、银行记录与未结账单，核实每笔回款。",
          "Reconcile payer notices with bank records and open freight bills.",
        )}
      />
      {add && <NewPayment close={() => show(false)} />}
      <LedgerNav />
      <section className="card">
        <div className="bill-tabs">
          {choices.map(([k, v]) => (
            <button key={k} aria-pressed={view === k} onClick={() => filter("view", k)}>
              {v}
            </button>
          ))}
        </div>
        <header className="card-header">
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              value={q}
              onChange={(e) => filter("q", e.target.value)}
              placeholder={t("客户、通知、付款参考或账单", "Customer, notice, transfer or bill")}
            />
          </label>
          {(params.get("bill") || params.get("customer")) && (
            <Link to="/receipts" className="link">
              {t("查看全部", "Clear filter")}
            </Link>
          )}
        </header>
        {!result.data ? (
          <Load {...result} />
        ) : (
          <>
            {!result.data.count && <Empty>{t("没有匹配的付款通知", "No matching notices")}</Empty>}
            {result.data.results.map((x) => (
              <Link key={x.id} className="rn-list" to={"/receipts/" + x.id}>
                <div>
                  <b>{x.company}</b>
                  <small>
                    {x.number} · {x.channel === "inbox" ? t("来件", "Inbox") : t("门户", "Portal")} ·{" "}
                    {x.contact}
                  </small>
                </div>
                <div>
                  {x.reference}
                  <small>
                    {x.paid_on} · {x.count} {t("张账单", "bills")}
                  </small>
                </div>
                <div>
                  <b>{amount(x.amount, x.currency)}</b>
                  <small>{nameOf(t, statuses, x.state)}</small>
                </div>
                <ChevronRight size={16} />
              </Link>
            ))}
            <Pager page={page} total={result.data.count} onPage={(n) => filter("page", n)} />
          </>
        )}
      </section>
    </>
  )
}

function Details({ item: a }: { item: Review }) {
  const { t } = useLang(),
    { workspace } = useApp()
  const [vote, decide] = useState<Vote>()
  const pending = a.state === "pending",
    can = pending && finance.includes(workspace.role)
  const plan = a.plan
  const title = nameOf(t, statuses, a.state)
  const m = (x: string) => money(x, a.currency)
  const markers = plan.findings
  const hints = markers
    ? ([
        [t("付款参考", "Reference"), markers.reference],
        [t("币种", "Currency"), markers.currency],
        [t("金额", "Amount"), markers.amount],
        [t("账单号", "Invoice numbers"), markers.bills.length === a.count],
      ] as const)
    : []
  return (
    <>
      <Heading
        title={a.number + " · " + title}
        back="/receipts"
        subtitle={
          a.company +
          " · " +
          (a.channel === "inbox" ? t("来件登记", "Entered by") : t("客户门户", "Client portal")) +
          " · " +
          a.contact +
          " · " +
          timestamp(a.at)
        }
        actions={
          <>
            {can && (
              <button className="btn" onClick={() => decide({ mode: "returned" })}>
                {t("退回通知", "Return notice")}
              </button>
            )}
            {can && !plan.blocks?.length && (
              <button className="btn primary" onClick={() => decide({ mode: "posted" })}>
                {t("登记实际到账", "Post verified receipt")}
              </button>
            )}
            {a.receipt && (
              <Link className="btn" to={"/remittances/" + a.receipt}>
                {a.receipt_number} ↗
              </Link>
            )}
          </>
        }
      />
      <div className="stack rn-detail">
        <section className="card bill-facts">
          {[
            [t("付款参考", "Reference"), a.reference, a.paid_on],
            [t("客户报付", "Reported"), amount(a.amount, a.currency), a.sender],
            [t("有效核销", "Applied"), amount(a.effective, a.currency), a.booked_on || "—"],
            [t("账单数", "Bills"), String(a.count), title],
          ].map(([k, x, v]) => (
            <div key={k}>
              <span>{k}</span>
              <b>{x}</b>
              <small>{v}</small>
            </div>
          ))}
        </section>
        {pending && (
          <Flag danger={!!plan.blocks.length}>
            {plan.blocks.length
              ? plan.blocks.map((k) => nameOf(t, blocks, k)).join(" · ")
              : plan.links.length
                ? t(
                    "已有账单分配相符的收款，请优先核实是否为同一笔。",
                    "An existing receipt matches the allocation. Verify it first.",
                  )
                : t(
                    "请核对银行到账记录及分配，客户提交的通知不产生账务。",
                    "Verify bank receipt and allocation. A notice creates no entries.",
                  )}
          </Flag>
        )}
        {!pending && (
          <section className="card card-body">
            <DetailList
              items={[
                [t("核实人", "Reviewed by"), a.reviewer || "—"],
                [t("时间", "Time"), a.decision ? timestamp(a.decision) : "—"],
                [t("核实依据", "Evidence"), a.evidence || "—"],
                [t("差异说明", "Differences"), plan.difference || "—"],
                [
                  a.state === "withdrawn"
                    ? t("撤回原因", "Reason")
                    : a.channel === "inbox"
                      ? t("内部说明", "Internal note")
                      : t("客户回复内容", "Reply to customer"),
                  a.reply || "—",
                ],
              ]}
            />
          </section>
        )}
        <section className="card">
          <header className="card-header">
            <h2>
              {a.channel === "inbox"
                ? t("付款来件", "Payment advice")
                : t("客户交件", "Customer evidence")}
            </h2>
            {a.filename && (
              <DownloadButton
                name={a.filename}
                path={"receipts/" + a.id + "/original"}
                label={t("下载原件", "Download source")}
              />
            )}
          </header>
          <div className="card-body stack">
            {a.note && <p>{a.note}</p>}
            {a.capture && <CaptureRecord plan={a.capture.plan} />}
            {a.filename && (
              <div>
                <b>{a.filename}</b>
                <small className="rn-sum">SHA-256 · {a.checksum}</small>
              </div>
            )}
            {markers ? (
              <>
                <div className="rn-hints">
                  {hints.map(([k, ok]) => (
                    <span key={k} data-ok={ok}>
                      {k} · {ok ? t("已找到", "Found") : t("待核", "Check")}
                    </span>
                  ))}
                </div>
                <p>
                  {t(
                    "仅标出原文中出现的文字与金额，不能证明银行已经入账。",
                    "Matches are based on text and amounts in the file. Verify bank records independently.",
                  )}
                </p>
              </>
            ) : (
              !a.text && (
                <small>
                  {a.filename
                    ? t("未提取到文字，请直接核对原件。", "No embedded text. Check the original.")
                    : t("未附凭据", "No attachment")}
                </small>
              )
            )}
            {a.text && (
              <details>
                <summary>{t("查看提取原文", "Extracted text")}</summary>
                <pre>{a.text}</pre>
              </details>
            )}
          </div>
        </section>
        <section className="card">
          <header className="card-header">
            <h2>
              {t("客户指定分配", "Payer allocation")} · {a.currency}
            </h2>
          </header>
          {a.items.map((x, i) => (
            <div key={x.bill} className="rn-entry">
              <div>
                <Link className="link" to={"/bills/" + x.bill}>
                  {x.reference} ↗
                </Link>
                <small>{x.delivery_number}</small>
              </div>
              <div>
                <small>{t("提交时未结", "Open at submission")}</small>
                {m(x.observed)}
              </div>
              {plan.bills && (
                <div>
                  <small>
                    {pending ? t("当前未结", "Current balance") : t("核实时未结", "Open at review")}
                  </small>
                  {m(plan.bills[i].balance)}
                </div>
              )}
              <div>
                <small>{t("本次分配", "Requested")}</small>
                <b>{m(x.amount)}</b>
              </div>
            </div>
          ))}
        </section>
        {pending && !!plan.matches?.length && (
          <section className="card">
            <header className="card-header">
              <h2>{t("核查已有流水", "Check existing entries")}</h2>
            </header>
            {plan.matches.map((r) => (
              <div key={r.id} className="rn-entry">
                <div>
                  <Link to={"/remittances/" + r.id} className="link">
                    {r.number} ↗
                  </Link>
                  <small>{r.reference}</small>
                </div>
                <div>
                  <b>{m(r.amount)}</b>
                  <small>{r.paid_on}</small>
                </div>
                <div>
                  {r.linked
                    ? t("已有通知", "Linked")
                    : !r.cash
                      ? t("预款业务", "Advance")
                      : r.reversed
                        ? t("存在冲回", "Reversed")
                        : r.exact
                          ? t("逐单分配相符", "Allocation matches")
                          : t("分配不符", "Mismatch")}
                  {r.same_ref && <small>{t("付款参考相同", "Same reference")}</small>}
                </div>
                {can && plan.links.includes(r.id) && (
                  <button className="btn primary" onClick={() => decide({ mode: "linked", receipt: r })}>
                    {t("关联已有收款", "Link existing receipt")}
                  </button>
                )}
              </div>
            ))}
          </section>
        )}
        {pending && !!plan.items?.length && (
          <section className="card">
            <header className="card-header">
              <h2>{t("新到账核销预览", "Proposed new allocations")}</h2>
            </header>
            {plan.items.map((x) => (
              <div key={x.charge} className="rn-entry">
                <div>
                  <b>{x.item}</b>
                  <small>
                    {x.invoice} · {x.job}
                  </small>
                </div>
                <div>
                  <small>{t("当前未结", "Due")}</small>
                  {m(x.balance)}
                </div>
                <div>
                  <small>{t("拟核销", "Proposed")}</small>
                  <b>{m(x.amount)}</b>
                </div>
                <div>
                  <small>{t("核销后", "After posting")}</small>
                  {m(x.after)}
                </div>
              </div>
            ))}
          </section>
        )}
      </div>
      {vote && <Decision record={a} vote={vote} close={() => decide(undefined)} />}
    </>
  )
}
export default function ReceiptDesk() {
  const { id } = useParams()
  const q = useQuery<Review>(id ? "receipts/" + id : null)
  if (!id) return <Queue />
  return q.data ? <Details item={q.data} /> : <Load {...q} />
}
