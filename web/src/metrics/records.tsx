// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useLocation } from "react-router-dom"
import { ChevronRight, ListFilter, X } from "lucide-react"
import { useApp, useLang } from "../api"
import { finance } from "../labels"
import { ReviewSelection } from "./followup-launch"
import { PrepareDelivered } from "../prebill/launch"
import { Empty, Modal, Pager } from "../ui"
import {
  text,
  type Item,
  type Result,
  type Change,
  type Measure,
  measure,
  useTitles,
  format,
  selectedCaption,
  picks,
  base,
} from "./data"

function more(measures: Measure[], primary: string) {
  return measures.filter((m) => m.key !== primary && m.mode !== "count").slice(0, 2)
}

function Compare({ row }: { row: Item }) {
  const { t } = useLang()
  const location = useLocation()
  const href = row.details.find((d) => d[2]?.startsWith("/booking-review/"))?.[2]
  if (!href) return null
  return (
    <Link className="link" to={href} state={{ from: location.pathname + location.search }}>
      {t("历史与跟进", "Compare and follow up")}
    </Link>
  )
}

function Proof({ r, row, close }: { r: Result; row: Item; close: () => void }) {
  const { t } = useLang(),
    { workspace } = useApp(),
    title = useTitles()
  return (
    <Modal title={row.number} close={close} size="large">
      <div className="modal-body stack mt-proof">
        <div className="actions">
          <Link className="btn primary" to={row.href}>
            {t("打开原始单据", "Open record")}
          </Link>
          {r.report.key === "forward" && <Compare row={row} />}
          {["volume", "service"].includes(r.report.key) && <ReviewSelection report={r} />}
          {r.report.key === "billflow" &&
            row.dimensions.billing_phase?.key === "unassigned" &&
            finance.includes(workspace.role) &&
            /^\/charges\/\d+$/.test(row.href) && (
              <Link className="btn" to={"/bills/new?charge=" + row.href.split("/").pop()}>
                {t("核对制单", "Prepare bill")}
              </Link>
            )}
          <span>
            {row.day} · {text(t, r.report.dates[r.scope.by])}
          </span>
        </div>
        <dl>
          {row.details
            .filter(([, v, href]) => v && !href?.startsWith("/booking-review/"))
            .map(([name, v, href], i) => (
              <div key={i}>
                <dt>{text(t, name)}</dt>
                <dd>
                  {href ? (
                    <Link className="link" to={href}>
                      {v}
                    </Link>
                  ) : (
                    v
                  )}
                </dd>
              </div>
            ))}
        </dl>
        <h3>{t("该记录的指标", "Measures on this record")}</h3>
        <dl>
          {r.report.measures.map((m) => (
            <div key={m.key} className={m.key === r.scope.metric ? "mt-active" : ""}>
              <dt>{text(t, m.title)}</dt>
              <dd>{format(m, row.values[m.key], t)}</dd>
            </div>
          ))}
        </dl>
        <h3>{t("分组依据", "Dimensions")}</h3>
        <dl>
          {Object.entries(row.dimensions).map(([k, d]) => (
            <div key={k}>
              <dt>{text(t, r.report.dimensions[k])}</dt>
              <dd>{title(k, d.label, row.dimensions)}</dd>
            </div>
          ))}
        </dl>
      </div>
    </Modal>
  )
}

export function Records({ data: r, change, page }: { data: Result; change: Change; page: number }) {
  const { t } = useLang(),
    title = useTitles()
  const [row, open] = useState<Item | null>(null)
  const m = measure(r),
    g = r.scope.group
  const hint = selectedCaption(r, title, t)
  const columns = [m, ...more(r.report.measures, m.key)]
  const value = r.selected.measures[m.key]
  return (
    <section className="card mt-records">
      <header className="card-header">
        <div>
          <h2>
            <ListFilter size={16} /> {t("构成明细", "Contributing records")} · {r.selected.count}
          </h2>
          <small>
            {text(t, m.title)} {format(m, value.value, t)}　{base(value, t, m)}
          </small>
        </div>
        <div className="actions">
          {r.selection.segment && (
            <button className="link" onClick={() => change({ ["f_" + g]: r.selection.segment }, true)}>
              {t("按此组筛选全表", "Filter entire report")}
            </button>
          )}
          <select
            aria-label={t("指标贡献", "Contribution")}
            value={r.selection.include}
            onChange={(e) => change({ include: e.target.value })}
          >
            {Object.entries(picks(t)).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </div>
      </header>
      {hint && (
        <div className="mt-subset">
          <span>{hint}</span>
          <button className="link" onClick={() => change({ segment: "", slice: "", include: "" })}>
            <X size={13} />
            {t("清除下钻", "Clear selection")}
          </button>
        </div>
      )}
      {["volume", "service"].includes(r.report.key) && <ReviewSelection report={r} />}
      {r.report.key === "billflow" && <PrepareDelivered report={r} />}
      {!r.results.length ? (
        <Empty
          action={
            page > 1 ? (
              <button className="btn" onClick={() => change({ page: "" })}>
                {t("回到首页", "First page")}
              </button>
            ) : null
          }
        >
          {t("当前条件下没有明细", "No records match this selection.")}
        </Empty>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{text(t, r.report.dates[r.scope.by])}</th>
                  <th>{t("来源单据", "Source")}</th>
                  <th>{text(t, r.report.dimensions[g])}</th>
                  {columns.map((k) => (
                    <th key={k.key} className="numeric">
                      {text(t, k.title)}
                      {k.unit && " · " + text(t, k.unit)}
                    </th>
                  ))}
                  <th>{t("依据", "Details")}</th>
                </tr>
              </thead>
              <tbody>
                {r.results.map((entry, i) => {
                  const d = entry.dimensions[g]
                  return (
                    <tr key={entry.number + i}>
                      <td>{entry.day}</td>
                      <td>
                        <Link to={entry.href} className="link">
                          {entry.number}
                        </Link>
                        <small>{entry.reference}</small>
                        {r.report.key === "forward" && <Compare row={entry} />}
                      </td>
                      <td>
                        <button className="link" onClick={() => change({ segment: d.key })}>
                          {title(g, d.label, entry.dimensions)}
                        </button>
                      </td>
                      {columns.map((c) => (
                        <td key={c.key} className="numeric">
                          {format(c, entry.values[c.key], t, c.unit === "%")}
                        </td>
                      ))}
                      <td>
                        <button className="link" onClick={() => open(entry)}>
                          {t("核对", "Inspect")}
                          <ChevronRight size={14} />
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <Pager
            page={page}
            total={r.selected.count}
            limit={25}
            onPage={(n) => change({ page: String(n) })}
          />
        </>
      )}
      {row && <Proof r={r} row={row} close={() => open(null)} />}
    </section>
  )
}
