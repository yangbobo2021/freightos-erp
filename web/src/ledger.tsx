// SPDX-FileCopyrightText: 2026 yangbobo2021
import { amount } from "./billing/data"
import { useState } from "react"
import { Link, useSearchParams, useParams } from "react-router-dom"
import { ArrowRight, Search } from "lucide-react"
import { queryString, useApp, useDebounced, useLang, useQuery } from "./api"
import { money, finance, leads } from "./labels"
import { Empty, Heading, Load, Pager, DetailList, FormFooter, Modal, Flag, useSubmit } from "./ui"
import { Card, See } from "./panels"
import { OpenAccount } from "./openAccount"
import type { Page, Payment } from "./types"
import { LedgerNav } from "./ledgerNav"

type Side = "AR" | "AP"
const buckets = ["current", "late30", "late60", "late90", "older", "balance"] as const
type Summary = { count: number } & Record<(typeof buckets)[number], string>
type Account = Summary & { party: string; currency: string }
type Sheet = Page<Account> & {
  totals: Record<string, Summary>
  date: string
  direction: Side
  currency: string
  party: string
}
type Entry = {
  funds: number | null
  source: "bank" | "advance" | "payment" | "refund" | "offset"
  cash: string
  version: number
  id: number
  number: string
  party: string
  reference: string
  direction: Side
  currency: string
  paid_on: string
  amount: string
  effective: string
  applied_currency: string
  exchange: null | { amount: string; currency: string; rate: string; terms?: string; evidence?: string }
  actor_name: string
  allocations: (Payment & {
    charge: number
    item: string
    invoice: string
    currency: string
    bank_amount: string | null
  })[]
}

function sourceLabel(v: Entry["source"], t: ReturnType<typeof useLang>["t"]) {
  return {
    bank: t("银行流水", "Direct"),
    payment: t("已批付款", "Approved payment"),
    advance: t("预收预付", "Advance"),
    offset: t("预款抵扣", "Deposit applied"),
    refund: t("余款退回", "Refund"),
  }[v]
}

function SidePicker({ value, onChange }: { value: Side; onChange: (s: Side) => void }) {
  const { t } = useLang()
  return (
    <div className="switcher">
      {(["AR", "AP"] as const).map((s) => (
        <button key={s} className={s === value ? "chosen" : ""} onClick={() => onChange(s)}>
          {s === "AR" ? t("应收", "Receivables") : t("应付", "Payables")}
        </button>
      ))}
    </div>
  )
}

function Amounts({ row, code }: { row: Summary; code: string }) {
  return (
    <>
      {buckets.map((k) => (
        <td
          key={k}
          className={
            "numeric " +
            (k === "balance" ? "strong" : k !== "current" && Number(row[k]) > 0 ? "negative" : "")
          }
        >
          {money(row[k], code)}
        </td>
      ))}
    </>
  )
}

function Groups({
  data,
  page,
  setPage,
}: {
  data: Sheet
  page: number
  setPage: (page: number) => void
}) {
  const { t } = useLang()
  const detail = (r: Account) =>
    "/aging?" + queryString({ party: r.party, direction: data.direction, currency: r.currency })
  const headings = [
    t("未逾期", "Current"),
    t("1–30 天", "1–30 days"),
    t("31–60 天", "31–60 days"),
    t("61–90 天", "61–90 days"),
    t("> 90 天", "90+ days"),
    t("未结合计", "Outstanding"),
  ]
  return data.count ? (
    <>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{t("往来单位", "Counterparty")}</th>
              <th>{t("币种", "Currency")}</th>
              {headings.map((h) => (
                <th className="numeric" key={h}>
                  {h}
                </th>
              ))}
              <th />
            </tr>
          </thead>
          <tbody>
            {Object.entries(data.totals).map(([code, row]) => (
              <tr className="aggregate" key={code}>
                <td>
                  {t("合计", "Total")} · {row.count} {t("笔", "items")}
                </td>
                <td>{code}</td>
                <Amounts row={row} code={code} />
                <td />
              </tr>
            ))}
            {data.results.map((r) => (
              <tr key={r.party + r.currency}>
                <td title={r.party}>
                  <Link className="link" to={detail(r)}>
                    {r.party}
                  </Link>
                </td>
                <td>{r.currency}</td>
                <Amounts row={r} code={r.currency} />
                <td>
                  <Link className="plain link" to={detail(r)}>
                    {t("对账", "Review")}
                    <ArrowRight size={14} />
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={page} total={data.count} onPage={setPage} />
    </>
  ) : (
    <Empty>{t("没有符合条件的未结账单", "No outstanding invoices in scope")}</Empty>
  )
}

export function Aging() {
  const { workspace } = useApp()
  const { t } = useLang()
  const [params, update] = useSearchParams()
  const party = params.get("party") || ""
  const side = params.get("direction") === "AP" ? "AP" : "AR"
  const [input, set] = useState("")
  const term = useDebounced(input)
  const page = Math.max(1, Number(params.get("page")) || 1)
  const args = queryString({
    direction: side,
    page,
    party,
    currency: params.get("currency"),
    q: party ? "" : term,
  })
  const result = useQuery<Sheet>(party ? null : "aging?" + args)
  return (
    <>
      <div className="noprint">
        <Heading
          back={party ? "/aging?direction=" + side : "/charges"}
          actions={
            party && (
              <>
                {side === "AR" &&
                  params.get("currency") &&
                  (finance.includes(workspace.role) || workspace.role === "auditor") && (
                    <Link
                      className="btn"
                      to={"/collections?" + queryString({ party, code: params.get("currency") })}
                    >
                      {t("查看回款跟进", "View collections")}
                    </Link>
                  )}
                <Link
                  className="btn"
                  to={
                    "/statements?" +
                    queryString({ direction: side, currency: params.get("currency"), party })
                  }
                >
                  {t("查看期间对账", "Period statement")}
                </Link>
              </>
            )
          }
          title={party ? t("往来对账", "Statement") : t("账龄与对账", "Aging & statements")}
          subtitle={t(
            "按原币统计已登记且尚未结清的账单。账龄按到期日计算。",
            "Open invoices by original currency, aged from their due dates.",
          )}
        />
      </div>
      <LedgerNav />
      {party ? (
        <OpenAccount
          key={JSON.stringify([workspace.id, side, party, params.get("currency")])}
          party={party}
          direction={side}
          currency={params.get("currency") || ""}
        />
      ) : (
        <section className="card">
          <div className="card-header">
            <SidePicker value={side} onChange={(s) => update({ direction: s })} />
            <label className="find">
              <Search size={16} />
              <input
                placeholder={t("搜索往来单位", "Find counterparty")}
                value={input}
                onChange={(e) => {
                  set(e.target.value)
                  if (page > 1) update({ direction: side }, { replace: true })
                }}
              />
            </label>
          </div>
          {result.data ? (
            <Groups
              data={result.data}
              page={page}
              setPage={(n) => update({ direction: side, page: String(n) })}
            />
          ) : (
            <Load {...result} />
          )}
        </section>
      )}
    </>
  )
}

export function Remittances() {
  const { t } = useLang()
  const [input, set] = useState("")
  const term = useDebounced(input)
  const [side, choose] = useState<Side>("AR")
  const [page, go] = useState(1)
  const result = useQuery<Page<Entry>>("remittances?" + queryString({ direction: side, page, q: term }))
  return (
    <>
      <Heading
        title={t("收付流水", "Remittances")}
        subtitle={t(
          "按流水参考号追溯每一笔核销和冲销。",
          "Review the allocation and reversals of each payment.",
        )}
      />
      <LedgerNav />
      <section className="card">
        <div className="card-header">
          <SidePicker
            value={side}
            onChange={(s) => {
              choose(s)
              go(1)
            }}
          />
          <label className="find">
            <Search size={16} />
            <input
              placeholder={t("搜索流水或单位", "Find reference or party")}
              value={input}
              onChange={(e) => {
                set(e.target.value)
                go(1)
              }}
            />
          </label>
        </div>
        {result.data ? (
          result.data.count ? (
            <>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      {[
                        t("收付编号", "Payment ID"),
                        t("流水参考号", "Reference"),
                        t("往来单位", "Party"),
                        t("收付日期", "Paid"),
                        t("原始金额", "Original"),
                        t("现金金额", "Cash"),
                        t("有效核销", "Applied"),
                        t("登记人", "User"),
                      ].map((n) => (
                        <th key={n}>{n}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {result.data.results.map((r) => (
                      <tr key={r.id}>
                        <td>
                          <Link className="link" to={"/remittances/" + r.id}>
                            {r.number}
                          </Link>
                        </td>
                        <td>
                          {r.reference}
                          <div className="hint">{sourceLabel(r.source, t)}</div>
                        </td>
                        <td>{r.party}</td>
                        <td>{r.paid_on}</td>
                        <td>
                          {r.currency} {money(r.amount, r.currency)}
                        </td>
                        <td>
                          {r.currency} {money(r.cash, r.currency)}
                        </td>
                        <td>{amount(r.effective, r.applied_currency)}</td>
                        <td>{r.actor_name}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pager page={page} total={result.data.count} onPage={go} />
            </>
          ) : (
            <Empty />
          )
        ) : (
          <Load {...result} />
        )}
      </section>
    </>
  )
}
function Reverse({ entry: r, close }: { entry: Entry; close: () => void }) {
  const { api, refresh, notice } = useApp(),
    { t } = useLang()
  const save = useSubmit(async (d, key) => {
    await api("remittances/" + r.id + "/reverse", {
      data: { reason: d.get("reason") },
      key,
      version: r.version,
    })
    notice(t("有效分配已全部冲销", "All active allocations reversed"))
    refresh()
    close()
  })
  return (
    <Modal title={t("冲销整笔流水", "Reverse payment")} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <Flag danger>
            {r.reference} · {r.exchange && amount(r.cash, r.currency) + " / "}
            {amount(r.effective, r.applied_currency)} ·{" "}
            {t(
              "本次将冲回所有仍有效的核销。此操作只更正系统记录。",
              "Reverse all active allocations in these records. No funds will be moved.",
            )}
          </Flag>
          <label>
            {t("冲销原因和凭据", "Reason and evidence")}
            <textarea rows={3} name="reason" maxLength={300} required />
          </label>
        </div>
        <FormFooter
          close={close}
          busy={save.busy}
          error={save.error}
          submit={t("确认冲销", "Confirm reversal")}
          danger
        />
      </form>
    </Modal>
  )
}
export function RemittanceView() {
  const { workspace } = useApp()
  const [reverse, ask] = useState(false)
  const { t } = useLang(),
    { id } = useParams()
  const query = useQuery<Entry>("remittances/" + id),
    data = query.data
  if (!data) return <Load {...query} />
  return (
    <>
      <Heading
        actions={
          leads.includes(workspace.role) &&
          Number(data.effective) > 0 && (
            <button className="btn negative" onClick={() => ask(true)}>
              {t("冲销整笔流水", "Reverse payment")}
            </button>
          )
        }
        back="/remittances"
        title={data.number}
        subtitle={data.party + " · " + data.direction + " · " + data.paid_on}
      />
      <div className="stack">
        {reverse && <Reverse entry={data} close={() => ask(false)} />}
        <Card title={t("交易凭据", "Payment details")}>
          <DetailList
            items={[
              [t("流水参考号", "Reference"), data.reference],
              [
                t("来源", "Source"),
                data.funds && (finance.includes(workspace.role) || workspace.role === "auditor") ? (
                  <Link className="link" to={"/funds/" + data.funds}>
                    {sourceLabel(data.source, t)} ↗
                  </Link>
                ) : (
                  sourceLabel(data.source, t)
                ),
              ],
              [t("现金金额", "Cash"), data.currency + " " + money(data.cash, data.currency)],
              [t("登记人", "User"), data.actor_name],
              [t("原始金额", "Original"), data.currency + " " + money(data.amount, data.currency)],
              [t("有效核销", "Applied"), amount(data.effective, data.applied_currency)],
            ]}
          />
        </Card>
        {data.exchange && (
          <Card title={t("异币收付", "Cross-currency settlement")}>
            <DetailList
              items={[
                [t("原账抵扣", "Bill settlement"), amount(data.exchange.amount, data.applied_currency)],
                [
                  t("两端金额折算比", "Implied rate"),
                  "1 " + data.applied_currency + " ≈ " + data.exchange.rate + " " + data.currency,
                ],
                ...(data.exchange.terms
                  ? [[t("结算约定", "Settlement terms"), data.exchange.terms] as [string, string]]
                  : []),
                ...(data.exchange.evidence
                  ? [[t("银行凭据", "Bank evidence"), data.exchange.evidence] as [string, string]]
                  : []),
              ]}
            />
          </Card>
        )}
        <Card title={t("核销分摊", "Allocations")} flush>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("费用编号", "Charge")}</th>
                  <th>{t("账单号", "Invoice")}</th>
                  <th>{t("项目", "Item")}</th>
                  <th>{t("分摊金额", "Applied")}</th>
                  {data.exchange && <th>{t("银行分摊", "Bank share")}</th>}
                  <th>{t("冲销原因", "Reversal reason")}</th>
                </tr>
              </thead>
              <tbody>
                {data.allocations.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <See kind="charges" id={r.charge}>
                        {r.number}
                      </See>
                    </td>
                    <td>{r.invoice}</td>
                    <td>{r.item}</td>
                    <td>
                      {r.reversed_reason ? (
                        <s>{amount(r.amount, r.currency)}</s>
                      ) : (
                        amount(r.amount, r.currency)
                      )}
                    </td>
                    {data.exchange && (
                      <td>
                        {r.bank_amount === null ? (
                          "—"
                        ) : r.reversed_reason ? (
                          <s>{amount(r.bank_amount, data.currency)}</s>
                        ) : (
                          amount(r.bank_amount, data.currency)
                        )}
                      </td>
                    )}
                    <td title={r.reversed_reason}>{r.reversed_reason || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </>
  )
}
