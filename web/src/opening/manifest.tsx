// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { Search } from "lucide-react"
import { useApp, useLang } from "../api"
import { money, finance } from "../labels"
import { modes, directions } from "../movement"
import { Empty, Pager, Status, Lane } from "../ui"
import { JobReference } from "./prior"
import { SourceRow } from "./line"
import {
  type Intent,
  type Batch,
  type Preview,
  type Balance,
  type FeeLink,
  type Job,
  type JobLink,
  lineTag,
  milli,
  side,
  position,
} from "./model"

type Action = (i: Intent) => void
function OpenItem({ line: r, entry: v, start }: { line: Balance; entry?: FeeLink; start?: Action }) {
  const { t } = useLang()
  const { workspace } = useApp()
  const changed = v && v.remaining !== null && milli(v.remaining) !== milli(r.balance)
  const eligible =
    v?.active && !v.held && !changed && v.state === "invoiced" && finance.includes(workspace.role)
  return (
    <>
      <td>
        <b>{r.invoice}</b>
        <small>
          {side(r.direction, t)} · {r.item}
        </small>
      </td>
      <td>
        {r.party}
        <small>
          {r.party_number} {r.job_reference}
        </small>
        {v?.prior_job && (
          <small>
            <JobReference match={v.prior_job} micro />
          </small>
        )}
      </td>
      <td>
        {r.issued_on}
        <small>
          {t("到期", "Due")} {r.due_on}
        </small>
      </td>
      <td className="numeric">
        <b>
          {r.currency} {money(r.balance, r.currency)}
        </b>
        <small>
          {t("原单", "Original")} {money(r.original, r.currency)}
        </small>
      </td>
      {v && (
        <td>
          <Link className="link" to={"/charges/" + v.charge}>
            {v.number}
          </Link>
          <small>
            {!v.active
              ? t("已转回", "Returned")
              : v.held
                ? t("转回待复核", "Return pending")
                : t("未结 ", "Open ") + r.currency + " " + money(v.remaining!, r.currency)}
          </small>
          {eligible && start && (
            <button
              type="button"
              className="link ob-action"
              onClick={() => start({ action: "request-return", line: r, fee: v })}
            >
              {t("申请转回", "Request return")}
            </button>
          )}
          {changed && (
            <small>{t("已有核销，请先核实", "Settlement recorded. Check payments first.")}</small>
          )}
        </td>
      )}
    </>
  )
}
function JobItem({ line: r, entry: v }: { line: Job; entry?: JobLink }) {
  const { t } = useLang()
  const m = r.master || r.existing
  return (
    <>
      <td>
        <Lane from={r.origin} to={r.destination} />
        <small>
          {t(...modes[r.mode])} · {t(...directions[r.direction])}
        </small>
      </td>
      <td>
        {r.party}
        <small>
          {r.party_number} · {r.assignee || t("未分派", "Unassigned")}
        </small>
      </td>
      <td>
        {r.hbl || r.booking || r.reference || (r.direct ? t("直单", "Direct") : "—")}
        <small>{m?.mbl || m?.master || m?.number || "—"}</small>
      </td>
      <td>
        <Status stage value={r.stage} text={position(r, t)} />
        <small>
          {r.packages ?? "—"} {t("件", "pcs")} · {r.weight ?? "—"} kg
        </small>
      </td>
      {v && (
        <td>
          <Link className="link" to={"/shipments/" + v.shipment}>
            {v.number}
          </Link>
          <small>{position(r, t, v.stage)}</small>
          {v.followup && (
            <Link className="link" to={"/tasks/" + v.followup}>
              {v.task} {v.completed ? "✓" : r.due_on}
            </Link>
          )}
        </td>
      )}
    </>
  )
}

export function Lines({ source, start }: { source: Preview | Batch; start?: Action }) {
  const { t } = useLang()
  const batch = "links" in source ? source : undefined
  const approved = batch?.state === "approved"
  const [query, setQuery] = useState("")
  const [page, setPage] = useState(1)
  const [selected, select] = useState<number>()
  const chosen = source.rows.find((x) => x.row === selected)
  const balances = source.kind === "balances"
  const term = query.trim().normalize("NFKC").toLowerCase()
  const filtered = term
    ? source.rows.filter((r) => {
        const link = batch?.links[r.row]
        const other =
          "invoice" in r
            ? [r.invoice, r.job_reference, r.currency, r.item]
            : [
                r.hbl,
                r.booking,
                r.assignee,
                r.reference,
                r.master?.mbl,
                r.existing?.mbl,
                r.master?.master,
                r.existing?.number,
                r.origin,
                r.destination,
                r.goods,
                ...r.boxes.map((b) => b.code),
              ]
        return [
          r.row,
          r.external,
          r.party,
          r.party_number,
          link?.number,
          ...(link && "shipment" in link ? [link.master_number, link.task] : []),
          ...other,
        ]
          .join(" ")
          .normalize("NFKC")
          .toLowerCase()
          .includes(term)
      })
    : source.rows
  const current = Math.min(page, Math.max(1, Math.ceil(filtered.length / 30)))
  const headers = balances
    ? [
        t("原账单", "Original bill"),
        t("往来方与业务号", "Party and job"),
        t("开立及到期", "Issue and due"),
        t("转入余额", "Brought forward"),
      ]
    : [
        t("路线", "Lane"),
        t("客户与接手人", "Customer and assignee"),
        t("分单与主单", "House and master"),
        t("原进度与件重", "Original stage and load"),
      ]
  const prompt = balances
    ? t("查找原账单、往来方或业务编号", "Find bill, party or job")
    : t("查找业务号、客户、运单号或箱号", "Find job, customer, waybill or container")
  return (
    <section className="card ob-lines ob-source-lines">
      <div className="card-header">
        <h2>{balances ? t("往来明细", "Balance details") : t("单票明细", "Shipment details")}</h2>
        <div className="ob-find">
          <Search size={16} />
          <input
            type="search"
            placeholder={prompt}
            aria-label={prompt}
            value={query}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.preventDefault()
            }}
            onChange={(e) => {
              setQuery(e.target.value)
              setPage(1)
            }}
          />
        </div>
      </div>
      {!filtered.length ? (
        <Empty>{t("没有符合条件的原记录。", "No matching source lines.")}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("原记录与行号", "Source and row")}</th>
                {headers.map((s, i) => (
                  <th key={s} className={balances && i === 3 ? "numeric" : ""}>
                    {s}
                  </th>
                ))}
                {approved && (
                  <th>
                    {balances ? t("当前费用", "Current charge") : t("当前单票", "Current shipment")}
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {filtered.slice(30 * (current - 1), 30 * current).map((r) => {
                const link = approved ? batch.links[r.row] : undefined
                return (
                  <tr key={r.row}>
                    <td>
                      <button type="button" className="link ob-show" onClick={() => select(r.row)}>
                        {r.external}
                        <small>
                          {lineTag(r.row, t)} · {t("查看", "View")}
                        </small>
                      </button>
                    </td>
                    {"invoice" in r ? (
                      <OpenItem
                        line={r}
                        entry={link && "line" in link ? link : undefined}
                        start={start}
                      />
                    ) : (
                      <JobItem line={r} entry={link && "shipment" in link ? link : undefined} />
                    )}
                    {approved && !link && <td>—</td>}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      <Pager total={filtered.length} limit={30} page={current} onPage={setPage} />
      {chosen && <SourceRow line={chosen} batch={batch} close={() => select(undefined)} />}
    </section>
  )
}
