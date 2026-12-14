// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Search, Download, CalendarClock } from "lucide-react"
import { Link } from "react-router-dom"
import { useApp, useLang, useQuery, queryString, saveBlob } from "../api"
import { Heading, Load, Empty, Pager } from "../ui"
import { finance, money, timestamp } from "../labels"
import type { Page, Lang } from "../types"
import { LedgerNav } from "../ledgerNav"
import { Card } from "../panels"
import { amount } from "../billing/data"
import { useLedgerQuery } from "../billing/filter"
import { actions, channels, note, outcomes, type Case, type Account, type PromiseRecord } from "./data"
import { Follow } from "./follow"
import "../billing/billing.css"
import "./collect.css"

function Queue() {
  const { t } = useLang(),
    { geography } = useApp()
  const { params, page, q, filter, query } = useLedgerQuery()
  const view = params.get("view") || "todo",
    currency = params.get("currency") || ""
  const data = useQuery<Page<Account> & { views: Record<string, number> }>(
    "collections/queue?" + queryString({ view, currency, q: query, page }),
  )
  const views = [
    ["todo", t("待处理", "To do")],
    ["mine", t("我负责的", "My accounts")],
    ["due", t("跟进到期", "Follow-up due")],
    ["overdue", t("可催收", "Collectible")],
    ["promise", t("付款承诺", "Open promises")],
    ["broken", t("已失约", "Missed")],
    ["held", t("暂停催收", "On hold")],
    ["all", t("全部", "All")],
  ]
  return (
    <>
      <Heading
        title={t("回款跟进", "Collections")}
        subtitle={t(
          "先处理承诺逾期、负责人变更和余额异常。每个往来单位按币种分开跟进。",
          "Review missed promises, changes in ownership and balance discrepancies by account and currency.",
        )}
      />
      <LedgerNav />
      <section className="card">
        <div className="bill-tabs">
          {views.map(([k, v]) => (
            <button key={k} aria-pressed={view === k} onClick={() => filter("view", k)}>
              {v} {data.data?.views[k] ?? ""}
            </button>
          ))}
        </div>
        <header className="card-header">
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              aria-label={t("查找往来单位", "Find account")}
              placeholder={t("查找往来单位", "Find account")}
              value={q}
              onChange={(e) => filter("q", e.target.value)}
            />
          </label>
          <div className="actions">
            <select
              value={currency}
              onChange={(e) => filter("currency", e.target.value)}
              aria-label={t("币种", "Currency")}
            >
              <option value="">{t("全部币种", "All currencies")}</option>
              {Object.keys(geography?.currencies || {}).map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </div>
        </header>
        {!data.data ? (
          <Load {...data} />
        ) : !data.data.count ? (
          <Empty>{t("当前范围没有需跟进的账目。", "No matching accounts.")}</Empty>
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {[
                      t("往来单位", "Account"),
                      t("建议行动", "Next step"),
                      t("负责人", "Owner"),
                      t("未结", "Open"),
                      t("暂停催收", "Held"),
                      t("可催收", "Collectible"),
                      t("付款承诺", "Promise"),
                    ].map((x, i) => (
                      <th key={x} className={i >= 3 && i <= 5 ? "numeric" : ""}>
                        {x}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.data.results.map((r) => {
                    const target = new URLSearchParams(params)
                    target.set("party", r.party)
                    target.set("code", r.currency)
                    return (
                      <tr key={r.party + "-" + r.currency}>
                        <td>
                          <Link className="link" to={"/collections?" + target}>
                            {r.party}
                          </Link>
                          <small>
                            {r.currency} · {t(r.count + " 笔应收", r.count + " open items")}
                          </small>
                        </td>
                        <td>
                          <span
                            className={
                              "bill-tag " + (r.rank === 0 ? "late" : r.rank < 3 ? "review" : "")
                            }
                          >
                            {actions(t)[r.advice.action]}
                          </span>
                          <small>
                            {r.days > 0
                              ? t("最长逾期 " + r.days + " 天", r.days + " days overdue")
                              : null}
                          </small>
                        </td>
                        <td>
                          {r.owner_name || "—"}
                          <small className={r.due ? "rc-due" : ""}>{r.follow_on}</small>
                        </td>
                        {[r.balance, r.held, r.collectible].map((n, i) => (
                          <td key={i} className="numeric">
                            {money(n, r.currency)}
                          </td>
                        ))}
                        <td>
                          {r.promise ? (
                            <>
                              {outcomes(t)[r.promise.state]}
                              <small>
                                {r.promise.by} · {money(r.promise.amount, r.currency)}
                              </small>
                            </>
                          ) : (
                            "—"
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <Pager page={page} total={data.data.count} onPage={(n) => filter("page", n)} />
          </>
        )}
      </section>
    </>
  )
}

function PromiseLine({ promise: p, code }: { promise: PromiseRecord; code: string }) {
  const { t } = useLang()
  return (
    <div className="rc-promise">
      <div className="actions">
        <span
          className={
            "bill-tag " +
            (["missed", "reopened", "reconcile"].includes(p.state)
              ? "late"
              : p.state === "kept"
                ? "paid"
                : "review")
          }
        >
          {outcomes(t)[p.state]}
        </span>
        <b>
          {p.by} · {amount(p.amount, code)}
        </b>
      </div>
      <p>
        {t("已兑现", "Paid")} {money(p.paid, code)}　{t("其中按时", "On time")} {money(p.on_time, code)}
        　{t("差额", "Gap")} {money(p.remaining, code)}
      </p>
      {p.receipts.map((x) => (
        <small key={x.id}>
          {x.paid_on}　
          {x.remittance ? (
            <Link to={"/remittances/" + x.remittance} className="link">
              {x.number}
            </Link>
          ) : (
            x.number
          )}
          　{amount(x.amount, code)}{" "}
          {x.bank_share && (
            <>
              · {t("银行分摊", "Bank share")} {amount(x.bank_share.amount, x.bank_share.currency)}{" "}
            </>
          )}
          {x.reversed && t("已冲回", "Reversed")}
        </small>
      ))}
    </div>
  )
}

function Draft({ row }: { row: Case }) {
  const { t, lang } = useLang()
  const [language, set] = useState<Lang>(lang)
  if (!row.draft) return null
  const draft = row.draft[language]
  return (
    <Card
      title={t("催收草稿", "Reminder draft")}
      actions={
        <>
          <select
            aria-label={t("草稿语言", "Draft language")}
            value={language}
            onChange={(e) => set(e.target.value as Lang)}
          >
            <option value="zh">中文</option>
            <option value="en">English</option>
          </select>
          <button
            className="btn"
            onClick={() =>
              saveBlob(
                new Blob([draft], { type: "text/plain;charset=utf-8" }),
                "Reminder-" + row.advice.date + "-" + row.currency + "-" + language + ".txt",
              )
            }
          >
            <Download size={15} />
            {t("下载草稿", "Download draft")}
          </button>
        </>
      }
    >
      <div className="rc-letter">{draft}</div>
      <small>
        {t(
          "仅含当前可催收账项。请核对内容和收件人后自行发送，联系完成再登记。",
          "Review items and recipient before sending separately. Record contact once completed.",
        )}
      </small>
    </Card>
  )
}

function AccountView({ party, code }: { party: string; code: string }) {
  const { t } = useLang(),
    { workspace } = useApp()
  const { params, update } = useLedgerQuery()
  const history = Math.max(1, Number(params.get("history")) || 1)
  const args = queryString({ party, currency: code, direction: "AR" })
  const res = useQuery<Case>("collections/account?" + args + "&page=" + history + "&limit=12")
  const [adding, set] = useState<Case | null>(null)
  const row = res.data
  const back = new URLSearchParams(params)
  for (const name of ["party", "code", "history"]) back.delete(name)
  const change = (n: number) => {
    const next = new URLSearchParams(params)
    if (n > 1) next.set("history", String(n))
    else next.delete("history")
    update(next, { replace: true })
  }
  if (!row) return <Load {...res} />
  return (
    <>
      <Heading
        title={party + " · " + code}
        back={"/collections?" + back}
        subtitle={t("应收跟进", "Collections") + "　" + row.advice.date}
        actions={
          <>
            <Link className="btn" to={"/aging?" + args}>
              {t("往来对账", "Open statement")}
            </Link>
            <Link className="btn" to={"/statements?" + args}>
              {t("查看期间对账", "Period statement")}
            </Link>
            {finance.includes(workspace.role) && row.advice.action !== "done" && (
              <button className="btn primary" onClick={() => set(row)}>
                {t("登记跟进", "Record follow-up")}
              </button>
            )}
          </>
        }
      />
      <LedgerNav />
      <div className="card bill-facts">
        {[
          [t("未结余额", "Balance"), row.balance],
          [t("未逾期", "Current"), row.current],
          [t("暂停催收", "On hold"), row.held],
          [t("可催收", "Collectible"), row.collectible],
        ].map(([v, n]) => (
          <div key={v}>
            <span>{v}</span>
            <b>{money(n, code)}</b>
          </div>
        ))}
      </div>
      <div className="rc-layout">
        <div className="stack">
          <div className="card rc-advice">
            <CalendarClock size={21} />
            <div>
              <b>{actions(t)[row.advice.action]}</b>
              <p>{note(row, t)}</p>
              <small>
                {row.owner_name || t("未分派", "Unassigned")}　
                {row.follow_on && t("下次跟进 ", "Review on ") + row.follow_on}　{row.advice.version}
              </small>
              {row.promise && <PromiseLine promise={row.promise} code={code} />}
            </div>
          </div>
          <Card title={t("应收明细", "Open items") + " · " + row.count} flush>
            {!row.items.length ? (
              <Empty>{t("已无未结账款", "No outstanding invoices")}</Empty>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>{t("账单 / 单票", "Bill / Job")}</th>
                      <th>{t("费用 / 到期日", "Item / Due date")}</th>
                      <th>{t("状态", "Status")}</th>
                      <th className="numeric">{t("余额", "Open")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {row.items.map((i) => (
                      <tr key={i.id}>
                        <td>
                          <Link className="link" to={i.link}>
                            {i.invoice}
                          </Link>
                          {i.shipment && (
                            <small>
                              <Link to={"/shipments/" + i.shipment}>{i.job}</Link>
                            </small>
                          )}
                        </td>
                        <td>
                          {i.item}
                          <small>{i.due_on}</small>
                        </td>
                        <td>
                          <span
                            className={"bill-tag " + (i.held ? "held" : i.collectible ? "review" : "")}
                          >
                            {i.held
                              ? t("暂停", "Held")
                              : i.collectible
                                ? t("逾期 " + i.days + " 天", i.days + "d late")
                                : t("未逾期", "Current")}
                          </span>
                        </td>
                        <td className="numeric">{money(i.amount, code)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
          <Draft row={row} />
        </div>
        <Card title={t("跟进记录", "Follow-up history") + " · " + row.history_count} flush>
          {!row.history.length ? (
            <Empty>{t("尚未登记跟进", "Nothing recorded yet")}</Empty>
          ) : (
            <>
              {row.history.map((a) => (
                <article className="rc-history" key={a.id}>
                  <small>
                    {timestamp(a.created_at)} · {a.actor} · {a.number}
                  </small>
                  <b>
                    {a.kind === "contact" ? t("已联系", "Contacted") : actions(t)[a.kind]}{" "}
                    {channels(t)[a.channel]}
                  </b>
                  <p>{a.evidence}</p>
                  {a.promise && <PromiseLine promise={a.promise} code={code} />}
                  {a.released && (
                    <p>
                      {t("撤回依据", "Withdrawn")} · {a.released}
                    </p>
                  )}
                  <small>
                    {a.owner} {a.next_on && " · " + a.next_on}
                  </small>
                  <details>
                    <summary>{t("查看当时依据", "View original basis")}</summary>
                    <small>
                      {actions(t)[a.advice.action]}　{a.advice.version}　{a.decision}
                    </small>
                    {a.snapshot.items.map((i) => (
                      <small key={i.id}>
                        <Link className="link" to={i.link}>
                          {i.invoice}
                        </Link>{" "}
                        · {i.item} · {amount(i.amount, code)}
                      </small>
                    ))}
                  </details>
                </article>
              ))}
              {row.history_count > 12 && (
                <Pager total={row.history_count} page={history} limit={12} onPage={change} />
              )}
            </>
          )}
        </Card>
      </div>
      {adding && (
        <Follow
          row={adding}
          close={() => set(null)}
          done={() => {
            set(null)
            change(1)
          }}
        />
      )}
    </>
  )
}

export default function Collections() {
  const { params } = useLedgerQuery()
  const party = params.get("party"),
    code = params.get("code")
  return (
    <div className="bill-page stack">
      {party && code ? <AccountView key={party + "-" + code} party={party} code={code} /> : <Queue />}
    </div>
  )
}
