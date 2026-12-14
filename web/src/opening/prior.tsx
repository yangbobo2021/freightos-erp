// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { Sparkles, RefreshCw } from "lucide-react"
import { useApp, useLang, useQuery, queryString } from "../api"
import { money } from "../labels"
import { Pager, Load } from "../ui"
import type { PriorJob, Shipment, Page } from "../types"
import { lineTag, side, type Side } from "./model"
import "./prior.css"

export function JobReference({ match, micro = false }: { match: PriorJob; micro?: boolean }) {
  const { t } = useLang()
  const ref = match.reference
  if (match.state === "matched")
    return (
      <Link title={ref} className="link" to={"/shipments/" + match.shipment + "?tab=charges"}>
        {micro ? match.number : ref + " → " + match.number}
      </Link>
    )
  const hint = {
    customer: t("应收客户不同", "Different AR customer"),
    date: t("交接日不同", "Different cutover date"),
    unmatched: t("未匹配在办票", "No matching shipment"),
    returned: t("已转回", "Returned"),
  }[match.state]
  return (
    <span className={match.state === "customer" || match.state === "date" ? "negative" : ""}>
      {!micro && ref + " · "}
      {hint}
    </span>
  )
}
type Line = {
  line: number
  row: number
  batch: number
  source: string
  charge: number
  number: string
  direction: Side
  party: string
  invoice: string
  currency: string
  balance: string
  applied: string
  remaining: string
  due_on: string
  late: boolean
  held: boolean
  active: boolean
}
type Totals = {
  direction: Side
  currency: string
  carried: string
  applied: string
  open: string
  late: string
  held: string
  returned: string
}
type Account = Page<Line> & { totals: Totals[] }

export function PriorAccount({ job }: { job: Shipment }) {
  const { t } = useLang(),
    { ask } = useApp()
  const [page, setPage] = useState(1)
  const { data, error, retry } = useQuery<Account>(
    "opening-balances/for-shipment?" + queryString({ shipment: job.id, page }),
  )
  if (!data) return <Load error={error} retry={retry} />
  const detail = t(
    "同一来源和交接日按原业务号核对。应收已核对客户，应付请核实供应商。金额单列，不计入本票毛利。",
    "Original reference, source system and cutover date match. AR matches the customer. Verify AP suppliers separately. These amounts are excluded from job margin.",
  )
  return (
    <section className="card prior">
      <div className="card-header">
        <h2>{t("原业务号期初往来", "Prior job balances")}</h2>
        <div className="actions">
          <button className="icon" title={t("刷新期初往来", "Refresh opening balances")} onClick={retry}>
            <RefreshCw size={16} />
          </button>
          {data.count > 0 && (
            <button
              className="btn ai"
              onClick={() =>
                ask({
                  shipment: job.id,
                  number: job.number,
                  question: t("查看全部收付", "Show all payments"),
                  runLocally: true,
                })
              }
            >
              <Sparkles size={15} />
              {t("核对收付", "Check payments")}
            </button>
          )}
        </div>
      </div>
      <p className="hint">
        {data.count
          ? detail
          : t(
              "未找到原业务号、来源与交接日均相符的已批准往来。可从期初往来核对原记录。",
              "No approved balances match the source, date and original job. Review the source records under Opening balances.",
            )}{" "}
        <Link className="link" to="/opening-balances">
          {t("期初往来", "Opening balances")} →
        </Link>
      </p>
      {data.count > 0 && (
        <>
          <div className="prior-totals">
            {data.totals.map((g) => (
              <div className="prior-total" key={g.direction + g.currency}>
                <b>
                  {side(g.direction, t)} · {g.currency}
                </b>
                <dl>
                  {[
                    [t("有效转入", "Net carried"), g.carried],
                    [t("接手后已核销", "Applied since"), g.applied],
                    [t("未结", "Open"), g.open],
                    [t("其中逾期", "Overdue"), g.late],
                    [t("其中暂停", "Held"), g.held],
                    [t("另已转回", "Returned"), g.returned],
                  ].map(([label, n], i) => (
                    <div key={i}>
                      <dt>{label}</dt>
                      <dd className={i === 2 ? "accent" : ""}>{money(n, g.currency)}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("费用与原账单", "Charge and original bill")}</th>
                  <th>{t("往来方", "Counterparty")}</th>
                  <th>{t("原到期日", "Original due")}</th>
                  <th className="numeric">{t("转入余额", "Brought forward")}</th>
                  <th className="numeric">{t("接手后已核销", "Applied since")}</th>
                  <th>{t("交接依据", "Evidence")}</th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((r) => (
                  <tr key={r.line}>
                    <td>
                      <Link to={"/charges/" + r.charge} className="link">
                        {r.number} · {r.invoice}
                      </Link>
                      <small className={r.late && r.active ? "negative" : ""}>
                        {!r.active
                          ? t("已转回", "Returned")
                          : r.held
                            ? t("转回待复核", "Held for review")
                            : r.late
                              ? t("逾期", "Overdue")
                              : t("未结", "Open")}{" "}
                        {r.currency} {money(r.remaining, r.currency)}
                      </small>
                    </td>
                    <td>
                      {r.party}
                      <small>{side(r.direction, t)}</small>
                    </td>
                    <td>{r.due_on}</td>
                    <td className="numeric">{money(r.balance, r.currency)}</td>
                    <td className="numeric">{money(r.applied, r.currency)}</td>
                    <td>
                      <Link className="link" to={"/opening-balances/" + r.batch}>
                        {r.source} · {lineTag(r.row, t)}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager page={page} total={data.count} onPage={setPage} />
        </>
      )}
    </section>
  )
}
