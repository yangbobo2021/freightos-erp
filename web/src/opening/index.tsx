// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useParams } from "react-router-dom"
import { Plus, Search } from "lucide-react"
import { queryString, useApp, useLang, useQuery } from "../api"
import { useLedgerQuery } from "../billing/filter"
import { timestamp } from "../labels"
import { LedgerNav } from "../ledgerNav"
import { Heading, Pager, Empty, Load, Status } from "../ui"
import type { Page } from "../types"
import { type Kind, type Request, writable, pageTitle, href, states, resource } from "./model"
import { Create, Template } from "./new"
import { Review } from "./review"
import "./opening.css"

function Register({ kind }: { kind: Kind }) {
  const { workspace } = useApp()
  const { t } = useLang()
  const balances = kind === "balances"
  const { page, q, query, filter, params } = useLedgerQuery()
  const state = params.get("state") || ""
  const { data, error, retry } = useQuery<Page<Request>>(
    resource(kind) + "?" + queryString({ page, q: query, state }),
  )
  const prompt = balances
    ? t("搜索批次、原系统或原账单", "Find batch, source or invoice")
    : t("搜索批次、原系统或原业务号", "Find batch, source or previous job")
  return (
    <div className="stack ob">
      <Heading
        title={pageTitle(kind, t)}
        subtitle={
          balances
            ? t(
                "接续应收应付。只将未结余额转入业务账。",
                "Carry open receivables and payables into the freight register.",
              )
            : t(
                "保留原建单日、在途进度和后续分工。",
                "Retain the original opening date, milestones and next assignments.",
              )
        }
        actions={
          <>
            <Template kind={kind} />
            {writable(kind, workspace.role) && (
              <Link className="btn primary" to={href(kind, "new")}>
                <Plus size={16} />
                {t("新建交接", "New cutover")}
              </Link>
            )}
          </>
        }
      />
      {balances && <LedgerNav />}
      <section className="card ob-lines">
        <div className="filters">
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              aria-label={prompt}
              value={q}
              maxLength={120}
              placeholder={prompt}
              onChange={(e) => filter("q", e.target.value)}
            />
          </label>
          <select
            aria-label={t("复核状态", "Review status")}
            value={state}
            onChange={(e) => filter("state", e.target.value)}
          >
            <option value="">{t("全部状态", "All statuses")}</option>
            {Object.entries(states(t)).map(([v, label]) => (
              <option value={v} key={v}>
                {label}
              </option>
            ))}
          </select>
        </div>
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {data.results.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>{t("交接批次", "Batch")}</th>
                      <th>{t("状态", "Status")}</th>
                      <th>{t("原系统", "Source")}</th>
                      <th>{t("交接基准日", "Cutover date")}</th>
                      <th className="numeric">
                        {balances ? t("原单数", "Bills") : t("单票数", "Shipments")}
                      </th>
                      <th>{t("经办人", "Prepared by")}</th>
                      <th>{t("处理人", "Decided by")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.results.map((b) => (
                      <tr key={b.id}>
                        <td>
                          <Link className="link strong" to={href(kind, b.id)}>
                            {b.number}
                          </Link>
                          {b.can_decide && (
                            <small className="accent">{t("可复核", "Ready for review")}</small>
                          )}
                        </td>
                        <td>
                          <Status value={b.state} text={states(t)[b.state]} />
                        </td>
                        <td>
                          {b.system}
                          <small>{b.source_name}</small>
                        </td>
                        <td>{b.cutoff}</td>
                        <td className="numeric">{b.summary.count}</td>
                        <td>
                          {b.preparer}
                          <small>{timestamp(b.created_at)}</small>
                        </td>
                        <td>
                          {b.reviewer || "—"}
                          {b.decided_at && <small>{timestamp(b.decided_at)}</small>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty>
                {q || state
                  ? t("没有符合条件的交接记录。", "No matching batches.")
                  : writable(kind, workspace.role)
                    ? t(
                        "请先下载模板，从原系统整理资料和核对报表。",
                        "Download the template and prepare the records and an independent control report.",
                      )
                    : t("尚无交接记录。", "No cutover batches yet.")}
              </Empty>
            )}
            <Pager total={data.count} page={page} onPage={(v) => filter("page", v)} />
          </>
        )}
      </section>
    </div>
  )
}
export default function Opening({ kind }: { kind: Kind }) {
  const { id } = useParams()
  const { workspace } = useApp()
  if (id === "new" && writable(kind, workspace.role)) return <Create kind={kind} />
  if (id && /^[1-9][0-9]*$/.test(id)) return <Review key={id} kind={kind} id={id} />
  return <Register kind={kind} />
}
