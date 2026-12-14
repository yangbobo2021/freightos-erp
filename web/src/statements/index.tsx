// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useParams } from "react-router-dom"
import { Search, Archive } from "lucide-react"
import { useApp, useLang, useQuery, queryString } from "../api"
import { day, money, timestamp } from "../labels"
import { Heading, Empty, Pager, Load, DownloadButton } from "../ui"
import type { Page } from "../types"
import { useLedgerQuery } from "../billing/filter"
import { amount, side } from "../billing/data"
import { LedgerNav } from "../ledgerNav"
import {
  ageNames,
  buckets,
  type Summary,
  type List,
  type Period,
  type Edition,
  type Report,
} from "./data"
import { Detail } from "./report"
import "../billing/billing.css"
import "./statement.css"

function History() {
  const { params, filter, query, page, q, update } = useLedgerQuery()
  const { t } = useLang()
  const party = params.get("party")
  const response = useQuery<Page<Edition>>(
    "statements?" +
      queryString({
        page,
        q: query,
        party,
        currency: params.get("currency"),
        direction: params.get("direction"),
      }),
  )
  return (
    <>
      <Heading
        title={t("历次对账版本", "Saved statements")}
        back="/statements"
        subtitle={t(
          "按确认时间保留，每次补录或更正后可另存新版本。",
          "Each version preserves its original figures after adjustments.",
        )}
      />
      <LedgerNav />
      <section className="card">
        <div className="card-header">
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              placeholder={t("查找版本或往来单位", "Statement or party")}
              aria-label={t("查找历史", "Find edition")}
              value={q}
              onChange={(e) => filter("q", e.target.value)}
            />
          </label>
          {party && (
            <button className="link" onClick={() => update({ archive: "1" })}>
              {t("查看全部", "Clear filters")}
            </button>
          )}
        </div>
        {!response.data ? (
          <Load {...response} />
        ) : !response.data.count ? (
          <Empty>{t("尚未保存对账版本", "No statements have been saved")}</Empty>
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {[
                      t("对账编号", "Statement"),
                      t("往来单位", "Party"),
                      t("期间", "Period"),
                      t("方向", "Direction"),
                      t("期末未结", "Closing"),
                      t("期末预款", "Advances"),
                      t("保存人", "Saved by"),
                    ].map((v, i) => (
                      <th key={i} className={i === 4 || i === 5 ? "numeric" : ""}>
                        {v}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {response.data.results.map((x) => (
                    <tr key={x.id}>
                      <td>
                        <Link className="link" to={"/statements/" + x.id}>
                          {x.number}
                        </Link>
                      </td>
                      <td>{x.party}</td>
                      <td>
                        {x.from_on} → {x.as_of}
                      </td>
                      <td>{side(x.direction, t)}</td>
                      <td className="numeric">{amount(x.summary.closing, x.summary.currency)}</td>
                      <td className="numeric">{amount(x.summary.available, x.summary.currency)}</td>
                      <td>
                        {x.actor}
                        <small>{timestamp(x.created_at)}</small>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={page} total={response.data.count} onPage={(p) => filter("page", p)} />
          </>
        )}
      </section>
    </>
  )
}

function Tabular({ result, age, period }: { result: List; age: boolean; period: Period }) {
  const { t } = useLang()
  const labels = age
    ? [...ageNames(t), t("逾期合计", "Overdue"), t("期末未结", "Closing")]
    : [
        t("期初未结", "Opening"),
        t("期初迁入净额", "Net carried in"),
        t("本期开立", "Billed"),
        t("冲减", "Credits"),
        t("异币抵账净额", "Net cross-currency settlement"),
        t("现金净额", "Net cash"),
        t("期末预款", "Advances"),
        t("期末未结", "Closing"),
        t("其中逾期", "Overdue"),
      ]
  const keys = age
    ? ([...buckets, "overdue", "closing"] as const)
    : ([
        "opening",
        "transfer",
        "booked",
        "credits",
        "fx_applied",
        "cash",
        "available",
        "closing",
        "overdue",
      ] as const)
  function cells(r: Summary) {
    return keys.map((k) => (
      <td className={"numeric " + (k === "overdue" && Number(r[k]) > 0 ? "overdue-amount" : "")} key={k}>
        {money(r[k] ?? "0", r.currency)}
      </td>
    ))
  }
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{t("往来单位", "Counterparty")}</th>
            <th>{t("币种", "Currency")}</th>
            {labels.map((v) => (
              <th key={v} className="numeric">
                {v}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Object.values(result.totals).map((r) => (
            <tr className="aggregate" key={r.currency}>
              <td>{t("原币合计", "Total")}</td>
              <td>{r.currency}</td>
              {cells(r)}
            </tr>
          ))}
          {result.results.map((r) => (
            <tr key={r.currency + r.party}>
              <td>
                <Link
                  className="link"
                  to={"/statements?" + queryString({ ...period, party: r.party, currency: r.currency })}
                >
                  {r.party}
                </Link>
                <small>
                  {r.count} {t("笔未结", "open")} · {r.items} {t("笔变动", "events")}
                  {r.inferred ? " *" : ""}
                </small>
              </td>
              <td>{r.currency}</td>
              {cells(r)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Index() {
  const { params, filter, page, q, query, update } = useLedgerQuery()
  const { t, lang } = useLang(),
    { geography } = useApp()
  const end = params.get("as_of") || day()
  const begin = params.get("from_on") || end.slice(0, 8) + "01"
  const currency = params.get("currency") || undefined
  const direction = params.get("direction") === "AP" ? "AP" : "AR"
  const party = params.get("party") || undefined
  const period: Period = { direction, as_of: end, from_on: begin, currency, party }
  const age = params.get("age") === "1"
  const invalid = begin > end || end > day()
  const args = "statements/period?" + queryString({ ...period, q: party ? "" : query })
  const list = useQuery<List>(!invalid && !party ? args + "&page=" + page : null)
  const detail = useQuery<Report>(!invalid && party ? args : null)
  const range = (a: string, b: string) => {
    const next = new URLSearchParams(params)
    next.set("as_of", b)
    next.set("from_on", a)
    next.delete("page")
    update(next, { replace: true })
  }
  function previous() {
    const now = new Date(end + "T00:00:00Z")
    if (!Number.isFinite(+now) || now.getUTCFullYear() < 2) return
    now.setUTCDate(0)
    const stop = now.toISOString().slice(0, 10)
    range(stop.slice(0, 8) + "01", stop)
  }
  return (
    <>
      {!party && (
        <>
          <Heading
            title={t("期间对账", "Account statements")}
            subtitle={t(
              "选择业务日期范围，打开往来单位查看逐笔变动与期末账龄。",
              "Choose a period and open a party for transactions and aging.",
            )}
            actions={
              <>
                <Link className="btn" to="/statements?archive=1">
                  <Archive size={15} />
                  {t("历次对账版本", "Saved statements")}
                </Link>
                {list.data && list.data.count > 0 && (
                  <DownloadButton
                    path={args + "&export=1&lang=" + lang}
                    name={"Portfold-" + direction + "-" + end + ".xlsx"}
                    label={t("导出全部", "Export all")}
                  />
                )}
              </>
            }
          />
          <LedgerNav />
        </>
      )}
      <div className="card period-filter noprint">
        {!party && (
          <div className="switcher">
            {["AR", "AP"].map((k) => (
              <button
                key={k}
                className={k === direction ? "chosen" : ""}
                onClick={() => filter("direction", k)}
              >
                {side(k, t)}
              </button>
            ))}
          </div>
        )}
        {party && (
          <Link
            className="link"
            to={"/statements?" + queryString({ direction, as_of: end, from_on: begin })}
          >
            {t("全部往来", "All parties")} ↗
          </Link>
        )}
        <label>
          {t("起始日", "From")}
          <input
            type="date"
            value={begin}
            max={day()}
            onChange={(e) => {
              if (e.target.value) filter("from_on", e.target.value)
            }}
          />
        </label>
        <label>
          {t("截止日", "Through")}
          <input
            type="date"
            value={end}
            max={day()}
            onChange={(e) => {
              if (e.target.value) filter("as_of", e.target.value)
            }}
          />
        </label>
        <div className="actions">
          <button className="btn tiny" onClick={previous}>
            {t("上一月", "Previous month")}
          </button>
          <button className="btn tiny" onClick={() => range(day().slice(0, 8) + "01", day())}>
            {t("本月", "This month")}
          </button>
        </div>
      </div>
      {invalid ? (
        <Empty>
          {t("请核对起止日，截止日不可晚于今天。", "Check the dates. The end cannot be in the future.")}
        </Empty>
      ) : party ? (
        detail.data ? (
          <Detail data={detail.data} />
        ) : (
          <Load {...detail} />
        )
      ) : (
        <section className="card">
          <div className="card-header">
            <label className="find">
              <Search size={16} />
              <input
                type="search"
                aria-label={t("查询往来单位", "Search parties")}
                value={q}
                onChange={(e) => filter("q", e.target.value)}
                placeholder={t("往来单位", "Counterparty")}
              />
            </label>
            <div className="actions">
              <select
                aria-label={t("币种", "Currency")}
                value={currency || ""}
                onChange={(e) => filter("currency", e.target.value)}
              >
                <option value="">{t("所有币种", "All currencies")}</option>
                {Object.keys(geography?.currencies || {}).map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
              <div className="switcher">
                <button className={!age ? "chosen" : ""} onClick={() => filter("age", "")}>
                  {t("期间汇总", "Summary")}
                </button>
                <button className={age ? "chosen" : ""} onClick={() => filter("age", "1")}>
                  {t("期末账龄", "Aging")}
                </button>
              </div>
            </div>
          </div>
          {!list.data ? (
            <Load {...list} />
          ) : !list.data.count ? (
            <Empty>
              {t("期间内没有变动或未结余额。", "No activity or open balances for this period.")}
            </Empty>
          ) : (
            <>
              <Tabular result={list.data} age={age} period={period} />
              <p className="period-tip">
                {t(
                  "现金净额包含本期预款及退回，抵扣不重复计入。星号表示有推定日期。",
                  "Net cash includes advances less refunds. Applied deposits are excluded. An asterisk marks inferred dates.",
                )}
              </p>
              <Pager page={page} total={list.data.count} onPage={(p) => filter("page", p)} />
            </>
          )}
        </section>
      )}
    </>
  )
}

export default function Statements() {
  const { id } = useParams()
  const { params } = useLedgerQuery()
  const read = useQuery<Edition>(id ? "statements/" + id : null)
  return (
    <div className="bill-page period-report">
      {id ? (
        read.data ? (
          <Detail data={read.data.report} edition={read.data} />
        ) : (
          <Load {...read} />
        )
      ) : params.get("archive") ? (
        <History />
      ) : (
        <Index />
      )}
    </div>
  )
}
