// SPDX-FileCopyrightText: 2026 yangbobo2021
import { RelatedPlans } from "../outcomes/related"
import { CrossPay } from "../billing/crosspay"
import { useState } from "react"
import { Link, useParams } from "react-router-dom"
import { Search, FilterX } from "lucide-react"
import { useApp, useLang, useQuery, queryString } from "../api"
import { finance, leads, timestamp } from "../labels"
import { Heading, DetailList, Load, Flag, Empty, Pager } from "../ui"
import { Card } from "../panels"
import { LedgerNav } from "../ledgerNav"
import type { Page } from "../types"
import { amount } from "../billing/data"
import { useLedgerQuery } from "../billing/filter"
import { purpose, stages, choices, type Order, type Request, type Action } from "./model"
import { Advance, Decision } from "./entry"
import { ChooseFees } from "./fees"
import "../billing/billing.css"
import "./funds.css"

function Status({ state }: { state: Request["state"] }) {
  const { t } = useLang()
  const tag = ["review", "approved"].includes(state)
    ? "review"
    : state === "available"
      ? "issued"
      : ["used", "posted"].includes(state)
        ? "paid"
        : ""
  return <span className={"bill-tag " + tag}>{stages(t)[state]}</span>
}
function Overview() {
  const { t } = useLang(),
    { workspace } = useApp()
  const { q, page, query, params, filter, update } = useLedgerQuery()
  const can = finance.includes(workspace.role)
  const shipment = params.get("shipment")
  const charge = params.get("charge")
  const bill = params.get("bill")
  const currency = params.get("currency")
  const party = params.get("party")
  const view = params.get("view") || ""
  const kind = params.get("kind") || ""
  const items = useQuery<Page<Request>>(
    "funds?" +
      queryString({
        page,
        q: query,
        shipment,
        charge,
        bill,
        currency,
        party,
        kind,
        state: view in stages(t) ? view : "",
        pending: view === "pending" ? 1 : "",
        todo: view === "todo" ? 1 : "",
        late: view === "late" ? 1 : "",
        mine: view === "mine" ? 1 : "",
      }),
  )
  const tabs = [
    ["", t("全部申请", "All requests")],
    ...(can ? [["pending", t("待我复核", "My reviews")]] : []),
    ["approved", t("待登记", "Awaiting proof")],
    ["available", t("待抵扣", "Available")],
    ["late", t("已逾期", "Overdue")],
    ["mine", t("我申请的", "My requests")],
  ]
  const close = () => filter("view", "")
  const scoped = shipment || charge || bill || party || currency
  return (
    <div className="bill-page">
      <Heading
        title={t("资金申请", "Funding requests")}
        subtitle={
          workspace.payment_review
            ? t("公司已启用强制付款审批", "Approval required for payables")
            : t("预收、预付与退回须经独立复核。", "Advances and refunds require independent review.")
        }
        actions={
          can && (
            <>
              <button className="btn" onClick={() => filter("view", "advance")}>
                {t("申请预收预付", "Request advance")}
              </button>
              <button className="btn primary" onClick={() => filter("view", "fees")}>
                {t("申请付款", "Request payment")}
              </button>
            </>
          )
        }
      />
      <LedgerNav />
      {can && view === "advance" && <Advance initial={Number(shipment) || null} close={close} />}
      {can && view === "fees" && (
        <ChooseFees scope={{ shipment, charge, currency, party }} close={close} />
      )}
      <section className="card">
        <div className="bill-tabs">
          {tabs.map(([k, v]) => (
            <button key={k} aria-pressed={view === k} onClick={() => filter("view", k)}>
              {v}
            </button>
          ))}
        </div>
        <div className="card-header">
          <label className="find">
            <Search size={16} />
            <input
              aria-label={t("搜索申请", "Search requests")}
              type="search"
              value={q}
              onChange={(e) => filter("q", e.target.value)}
              placeholder={t("申请、单位、单票或流水号", "Request, party, job or bank ref")}
            />
          </label>
          <div className="actions">
            <select
              value={kind}
              aria-label={t("申请类型", "Request type")}
              onChange={(e) => filter("kind", e.target.value)}
            >
              <option value="">{t("全部类型", "All types")}</option>
              <option value="payment">{t("供应商付款", "Supplier payments")}</option>
              <option value="advance">{t("预收预付", "Advances")}</option>
              <option value="refund">{t("退回", "Refunds")}</option>
            </select>
            <select
              value={view}
              aria-label={t("申请状态", "Request state")}
              onChange={(e) => filter("view", e.target.value)}
            >
              {[
                ...tabs,
                ...Object.entries(stages(t)).filter(([k]) => !tabs.some(([id]) => id === k)),
              ].map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            {!!params.size && (
              <button className="icon" title={t("清除筛选", "Clear filters")} onClick={() => update({})}>
                <FilterX />
              </button>
            )}
          </div>
        </div>
        {scoped && (
          <div className="bill-scope">
            {shipment ? (
              <Link to={"/shipments/" + shipment + "?tab=charges"}>
                {t("当前单票", "Current job")} ↗
              </Link>
            ) : bill ? (
              <Link to={"/bills/" + bill}>{t("当前账单", "Current bill")} ↗</Link>
            ) : charge ? (
              <Link to={"/charges/" + charge}>{t("当前费用", "Current charge")} ↗</Link>
            ) : (
              party + " · " + currency
            )}
          </div>
        )}
        {!items.data ? (
          <Load {...items} />
        ) : !items.data.count ? (
          <Empty>{t("没有符合条件的申请", "No matching requests")}</Empty>
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {[
                      t("申请编号", "Request"),
                      t("往来单位", "Party"),
                      t("类型", "Type"),
                      t("状态", "State"),
                      t("计划日", "Planned"),
                      t("申请金额", "Amount"),
                      t("可用余额", "Available"),
                      t("申请人", "Requested by"),
                    ].map((v, i) => (
                      <th key={v} className={i === 5 || i === 6 ? "numeric" : ""}>
                        {v}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {items.data.results.map((x) => (
                    <tr key={x.id}>
                      <td>
                        <Link className="link" to={"/funds/" + x.id}>
                          {x.number}
                        </Link>
                        <small>{x.job}</small>
                      </td>
                      <td>{x.party}</td>
                      <td>{purpose(x, t)}</td>
                      <td>
                        <Status state={x.state} />
                      </td>
                      <td>
                        {x.planned_on}
                        {x.late && <small>{t("已逾期", "Late")}</small>}
                      </td>
                      <td className="numeric">{amount(x.amount, x.currency)}</td>
                      <td className="numeric">
                        {x.kind === "advance" ? amount(x.remaining, x.currency) : "—"}
                      </td>
                      <td>{x.applicant}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={page} total={items.data.count} onPage={(p) => filter("page", p)} />
          </>
        )}
      </section>
    </div>
  )
}

function RecordView({ o }: { o: Order }) {
  const { t } = useLang(),
    { workspace, user } = useApp()
  const [action, ask] = useState<Action | "offset">()
  const c = o.currency
  const can = finance.includes(workspace.role)
  const own = user.username === o.applicant
  const blocked = o.lines.some((x) => x.changed)
  const locked = o.refunds.some((x) => ["approved", "review"].includes(x.state))
  const close = () => ask(undefined)
  const labels = choices(t)
  return (
    <div className="bill-page">
      <Heading
        back="/funds"
        title={
          <>
            {o.number} <Status state={o.state} />
          </>
        }
        subtitle={o.party + " · " + purpose(o, t)}
        actions={
          can && (
            <>
              {["review", "approved"].includes(o.state) && (own || leads.includes(workspace.role)) && (
                <button className="btn" onClick={() => ask("cancel")}>
                  {labels.cancel}
                </button>
              )}
              {o.state === "review" && !own && (
                <>
                  <button className="btn" onClick={() => ask("reject")}>
                    {labels.reject}
                  </button>
                  <button disabled={blocked} className="btn primary" onClick={() => ask("approve")}>
                    {labels.approve}
                  </button>
                </>
              )}
              {o.state === "approved" && o.kind === "payment" && (
                <CrossPay group={o} order={o} disabled={blocked} />
              )}
              {o.state === "approved" && (
                <button className="btn primary" disabled={blocked} onClick={() => ask("record")}>
                  {labels.record}
                </button>
              )}
              {o.state === "available" && !locked && (
                <>
                  <button className="btn" onClick={() => ask("refund")}>
                    {labels.refund}
                  </button>
                  <button className="btn primary" onClick={() => ask("offset")}>
                    {t("抵扣预款", "Apply advance")}
                  </button>
                </>
              )}
            </>
          )
        }
      />
      <div className="stack">
        <RelatedPlans kind="funds" row={o} />
        {blocked && (
          <Flag danger>
            {t(
              "原账单已更新。请撤回后核对并重新申请。",
              "The original bill changed. Withdraw this request and verify the new figures.",
            )}
          </Flag>
        )}
        {locked && (
          <Flag>
            {t("有正在处理的退回申请，暂时停止抵扣。", "A refund is pending. This balance is on hold.")}
          </Flag>
        )}
        {own && o.state === "review" && (
          <Flag>
            {t(
              "等待另一位财务或主管复核。确认实际收付前，账面余额保持不变。",
              "A colleague must review this request. Balances change only on recording payment.",
            )}
          </Flag>
        )}
        <section className="card bill-facts">
          {[
            [t("申请金额", "Requested"), amount(o.amount, c), o.direction],
            [t("计划日", "Planned"), o.planned_on, o.late ? t("已逾期", "Overdue") : purpose(o, t)],
            [
              t("可用预款", "Available"),
              o.kind === "advance" ? amount(o.remaining, c) : "—",
              o.last_on || "",
            ],
            [t("申请人", "Requested by"), o.applicant, timestamp(o.created_at)],
          ].map(([head, value, desc]) => (
            <div key={head}>
              <small>{head}</small>
              <strong>{value}</strong>
              <small>{desc}</small>
            </div>
          ))}
        </section>
        <Card title={t("用途与复核", "Purpose and review")}>
          <DetailList
            items={[
              [t("用途", "Purpose"), o.reason],
              [t("申请依据", "Evidence"), o.evidence],
              ...(o.shipment
                ? [
                    [
                      t("关联单票", "Shipment"),
                      <Link className="link" to={"/shipments/" + o.shipment + "?tab=charges"}>
                        {o.job}
                      </Link>,
                    ] as [string, React.ReactNode],
                  ]
                : []),
              ...(o.source
                ? [
                    [
                      t("原预款", "Advance"),
                      <Link className="link" to={"/funds/" + o.source}>
                        {o.source_number}
                      </Link>,
                    ] as [string, React.ReactNode],
                  ]
                : []),
              [
                t("复核人", "Reviewer"),
                o.reviewer + (o.reviewed_at ? " · " + timestamp(o.reviewed_at) : ""),
              ],
              [t("复核意见", "Review note"), o.opinion],
              ...(o.cancelled_at
                ? [
                    [
                      t("撤回记录", "Withdrawal"),
                      o.cancelled_by + " · " + timestamp(o.cancelled_at) + " · " + o.cancellation,
                    ] as [string, string],
                  ]
                : []),
            ]}
          />
        </Card>
        {!!o.lines.length && (
          <Card title={t("付款分配", "Requested payments")} flush>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("费用", "Charge")}</th>
                    <th>{t("单票", "Shipment")}</th>
                    <th>{t("供应商账单", "Supplier bill")}</th>
                    <th className="numeric">{t("申请时未付", "Available then")}</th>
                    <th className="numeric">{t("申请金额", "Requested")}</th>
                  </tr>
                </thead>
                <tbody>
                  {o.lines.map((x) => (
                    <tr key={x.charge}>
                      <td>
                        <Link className="link" to={"/charges/" + x.charge}>
                          {x.number}
                        </Link>
                        <small>{x.item}</small>
                      </td>
                      <td>
                        {x.shipment ? (
                          <Link className="link" to={"/shipments/" + x.shipment + "?tab=charges"}>
                            {x.job}
                          </Link>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        {x.bill ? (
                          <Link className="link" to={"/bills/" + x.bill}>
                            {x.invoice}
                            <small>{x.bill_number}</small>
                          </Link>
                        ) : (
                          x.invoice
                        )}
                      </td>
                      <td className="numeric">{amount(x.due, c)}</td>
                      <td className="numeric">{amount(x.amount, c)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}
        {!!o.moves.length && (
          <Card title={t("已登记收付与抵扣", "Transfers and allocations")} flush>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("收付编号", "Remittance")}</th>
                    <th>{t("流水 / 凭据", "Reference / Proof")}</th>
                    <th>{t("日期", "Date")}</th>
                    <th>{t("登记人", "Recorded by")}</th>
                    <th className="numeric">{t("金额", "Amount")}</th>
                    <th className="numeric">{t("已冲回", "Reversed")}</th>
                  </tr>
                </thead>
                <tbody>
                  {o.moves.map((x) => (
                    <tr key={x.remittance}>
                      <td>
                        <Link className="link" to={"/remittances/" + x.remittance}>
                          {x.number}
                        </Link>
                        <small>
                          {x.kind === "offset" ? t("内部抵扣", "Internal allocation") : purpose(o, t)}
                        </small>
                      </td>
                      <td>
                        {x.reference}
                        <small>{x.evidence}</small>
                      </td>
                      <td>{x.paid_on}</td>
                      <td>{x.actor}</td>
                      <td className="numeric">
                        {amount(x.amount, c)}
                        {x.bank_currency !== c && (
                          <small>
                            {t("银行实付", "Bank payment")} · {amount(x.bank_amount, x.bank_currency)}
                          </small>
                        )}
                      </td>
                      <td className="numeric">{amount(x.reversed, c)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}
        {!!o.refunds.length && (
          <Card title={t("余款退回", "Refunds")}>
            <div className="stack">
              {o.refunds.map((r) => (
                <div key={r.id} className="actions">
                  <Link className="link" to={"/funds/" + r.id}>
                    {r.number}
                  </Link>
                  <Status state={r.state} />
                  <b>{amount(r.amount, c)}</b>
                </div>
              ))}
            </div>
          </Card>
        )}
      </div>
      {action &&
        (action === "offset" ? (
          <ChooseFees o={o} close={close} />
        ) : (
          <Decision o={o} action={action} close={close} />
        ))}
    </div>
  )
}
export default function Funds() {
  const { id } = useParams()
  const row = useQuery<Order>(id ? "funds/" + id : null)
  return id ? row.data ? <RecordView key={id} o={row.data} /> : <Load {...row} /> : <Overview />
}
