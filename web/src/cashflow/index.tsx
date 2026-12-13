// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useEffect } from "react"
import { Link } from "react-router-dom"
import { RotateCw, Search } from "lucide-react"
import { useApp, useLang, useQuery, queryString } from "../api"
import { DownloadButton, Heading, Load, Empty, Pager } from "../ui"
import { money } from "../labels"
import { LedgerNav } from "../ledgerNav"
import { useLedgerQuery } from "../billing/filter"
import { Calendar } from "./calendar"
import { basis, bands, type Flow, type Item, type Band } from "./data"
import "../billing/billing.css"
import "./cash.css"

function Source({ item: r }: { item: Item }) {
  const { t } = useLang()
  return (
    <tr>
      <td>
        {r.scheduled || "—"}
        <small>
          {r.planned ? t("计划 ", "Plan ") + r.planned : r.due ? t("到期 ", "Due ") + r.due : ""}
        </small>
      </td>
      <td>
        {r.party}
        <small>
          {r.charge ? r.item : r.item === "advance" ? t("预款", "Advance") : t("退款", "Refund")}
        </small>
      </td>
      <td>
        {r.charge && (
          <Link className="link" to={r.bill ? "/bills/" + r.bill : "/charges/" + r.charge}>
            {r.invoice || r.number}
          </Link>
        )}
        {r.shipment && (
          <small>
            <Link className="link" to={"/shipments/" + r.shipment}>
              {r.job}
            </Link>
          </small>
        )}
        {r.order && (
          <small>
            <Link className="link" to={"/funds/" + r.order}>
              {r.order_number}
            </Link>
          </small>
        )}
        {r.promise && (
          <small>
            <Link
              className="link"
              to={"/collections?" + queryString({ party: r.party, code: r.currency })}
            >
              {r.promise_number}
            </Link>
          </small>
        )}
      </td>
      <td>
        <b>{basis(t)[r.method]}</b>
        {r.sample && (
          <small>
            {r.sample.median !== null
              ? t("中位延迟 " + r.sample.median + " 天", r.sample.median + "d median lag")
              : t("历史依据不足", "Insufficient history")}{" "}
            · {t("结清 ", "Settled ") + r.sample.settled + "/" + r.sample.sample}
          </small>
        )}
        {r.due && r.planned && <small>{t("到期日 ", "Due ") + r.due}</small>}
        {r.direction === "AR" && r.charge && !r.promise && r.band === "unknown" && (
          <small>
            <Link
              className="link"
              to={"/collections?" + queryString({ party: r.party, code: r.currency })}
            >
              {t("查看回款跟进", "Review collections")}
            </Link>
          </small>
        )}
      </td>
      <td className="numeric">{r.direction === "AR" ? money(r.amount, r.currency) : "—"}</td>
      <td className="numeric">{r.direction === "AP" ? money(r.amount, r.currency) : "—"}</td>
    </tr>
  )
}

export default function CashFlow() {
  const { t, lang } = useLang(),
    { workspace, user } = useApp()
  const { params, page, q, query, update, filter } = useLedgerQuery()
  const days = Number(params.get("days")) || 30,
    basis = params.get("basis") || "history",
    focus = params.get("focus") || "",
    band = (params.get("band") || "window") as Band,
    side = params.get("side") || "",
    on = params.get("on") || ""
  const scope = { days, basis, q: query }
  const key = [workspace.id, user.id, workspace.role, lang, queryString(scope)].join("|")
  const [last, retain] = useState<{ key: string; data: Flow }>()
  const data = useQuery<Flow>(
    "cashflow?" + queryString({ ...scope, page, pick: 1, focus, band, side, on }),
  )
  const result = data.data
  useEffect(() => {
    if (result) retain({ key, data: result })
  }, [key, result])
  const view = result || (data.loading && last?.key === key ? last.data : null)
  const group = view?.totals.find((r) => r.currency === view.focus)
  const adjust = (changes: Record<string, string>) => {
    const out = new URLSearchParams(params)
    out.delete("page")
    for (const [k, v] of Object.entries(changes))
      if (v) out.set(k, v)
      else out.delete(k)
    update(out, { replace: true })
  }
  const labels = bands(t)
  return (
    <div className="bill-page cash-page">
      <Heading
        title={t("收付预测", "Cash outlook")}
        subtitle={t(
          "按原币估算未结账款、已批预款和退款。待确认及暂停款项不进入预计净流入。",
          "Expected receipts and disbursements by currency. Held and unscheduled amounts are excluded from net flow.",
        )}
        actions={
          <>
            <button className="btn" onClick={data.retry} disabled={data.loading}>
              <RotateCw size={15} />
              {t("刷新", "Refresh")}
            </button>
            {result && group && (
              <DownloadButton
                label={t("导出全部币种", "Export all currencies")}
                name={"Cash-" + result.as_of + "-" + result.digest.slice(0, 10) + ".xlsx"}
                path={"cashflow?" + queryString({ ...scope, export: 1, lang, digest: result.digest })}
              />
            )}
          </>
        }
      />
      <LedgerNav />
      <section className="card">
        <header className="card-header">
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              placeholder={t("按往来单位筛选", "Search accounts")}
              aria-label={t("按往来单位筛选", "Search accounts")}
              value={q}
              onChange={(e) => adjust({ q: e.target.value, on: "" })}
            />
          </label>
          <div className="actions">
            <select
              value={days}
              aria-label={t("预测期间", "Horizon")}
              onChange={(e) => adjust({ days: e.target.value, on: "" })}
            >
              {[7, 14, 30, 60, 90].map((v) => (
                <option key={v} value={v}>
                  {t("未来 " + v + " 天", v + " days")}
                </option>
              ))}
            </select>
            <select
              value={basis}
              aria-label={t("预计依据", "Estimation")}
              onChange={(e) => adjust({ basis: e.target.value, on: "" })}
            >
              <option value="history">{t("参考历史结清速度", "Use settlement history")}</option>
              <option value="terms">{t("按约定账期", "Contract terms")}</option>
            </select>
          </div>
        </header>
        {!view ? (
          <Load {...data} />
        ) : !group ? (
          <Empty>{t("没有匹配的未结账款或资金申请。", "No matching invoices or requests.")}</Empty>
        ) : (
          <>
            <div className="bill-tabs">
              {view.totals.map((g) => (
                <button
                  key={g.currency}
                  aria-pressed={g.currency === group.currency}
                  onClick={() => adjust({ focus: g.currency, on: "" })}
                >
                  {g.currency}
                </button>
              ))}
              <span className="cf-range">{view.as_of + " — " + view.through + " · " + view.zone}</span>
            </div>
            <Calendar
              key={group.currency + key}
              group={group}
              start={view.as_of}
              span={days}
              on={on}
              pick={(date) => adjust({ on: date, band: "window", side: "" })}
            />
          </>
        )}
      </section>
      {view && group && (
        <>
          <section className="card cf-detail">
            <div className="cash-sets">
              {(Object.keys(labels) as Band[]).map((k) => {
                const x = group.buckets[k]
                return (
                  <button
                    key={k}
                    aria-pressed={k === band}
                    onClick={() => adjust({ band: k, on: "", side: "" })}
                  >
                    <b>
                      {labels[k]} <span>{x.count}</span>
                    </b>
                    <small>{t("收 ", "In ") + money(x.AR, group.currency)}</small>
                    <small>{t("付 ", "Out ") + money(x.AP, group.currency)}</small>
                  </button>
                )
              })}
            </div>
            <header className="card-header">
              <h2>
                {group.currency + " · " + labels[band]}{" "}
                {on && (
                  <button className="link" onClick={() => adjust({ on: "" })}>
                    {on} ×
                  </button>
                )}
              </h2>
              <div className="actions">
                <select
                  value={side}
                  aria-label={t("收付方向", "Cash direction")}
                  onChange={(e) => filter("side", e.target.value)}
                >
                  <option value="">{t("全部收付", "Both directions")}</option>
                  <option value="AR">{t("收款", "Receipts")}</option>
                  <option value="AP">{t("付款", "Disbursements")}</option>
                </select>
              </div>
            </header>
            {!result ? (
              <Load {...data} />
            ) : !result.count ? (
              <Empty>{t("该范围内没有款项。", "No items in this selection.")}</Empty>
            ) : (
              <>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        {[
                          t("预计日", "Expected"),
                          t("单位与项目", "Account / item"),
                          t("关联单据", "Source"),
                          t("预计依据", "Basis"),
                          t("收款", "Incoming"),
                          t("付款", "Outgoing"),
                        ].map((x, i) => (
                          <th key={x} className={i > 3 ? "numeric" : ""}>
                            {x}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {result.results.map((x, i) => (
                        <Source key={x.number + i} item={x} />
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pager total={result.count} page={page} onPage={(n) => filter("page", n)} />
              </>
            )}
          </section>
          <details className="cf-guide">
            <summary>
              {t("计算范围与历史样本", "Calculation notes")} · {view.method} · {view.digest.slice(0, 10)}
            </summary>
            <p>
              {t(
                "预测从今天开始。先按最早到期顺序分配有效承诺，付款申请按已批明细分配，剩余款项才按账期或历史推算。分配只影响预测。未批、逾期未执行和失约款项需要重新确认。",
                "Today is included. Promises are assigned by oldest due date, payments by approved items. Only residual amounts use terms or history. No postings are made. Pending or missed plans are unscheduled.",
              )}
            </p>
            <p>
              {t(
                "按同一方向、往来单位和币种，参考过去 " +
                  view.lookback +
                  " 天已到期的账单，保留未结样本。按当前逾期天数筛选后至少需 " +
                  view.min_sample +
                  " 张，其中结清不少于 " +
                  view.min_settled +
                  " 张。无法可靠计算时，未逾期沿用到期日，逾期转待确认。",
                "Settlement history uses the last " +
                  view.lookback +
                  " days of maturities per account, direction and currency, including open invoices. At the current age, at least " +
                  view.min_sample +
                  " invoices and " +
                  view.min_settled +
                  " settlements are needed. Otherwise terms apply and overdue items remain unscheduled.",
              )}
            </p>
            <p>
              {t(
                "导出包含当前往来单位筛选下所有币种和日期。每个币种的收付额分开统计。",
                "Exports include all currencies and dates matching the account filter. Totals remain separate by currency.",
              )}
            </p>
          </details>
        </>
      )}
    </div>
  )
}
