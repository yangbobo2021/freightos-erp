// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { ChevronRight, Search, X, Check, Plus, RefreshCw } from "lucide-react"
import { useDebounced, useLang, useQuery } from "../api"
import { Empty, Load, Pager } from "../ui"
import { icons, modeLabel, categories, nameOf } from "../movement"
import { jobInfo, type Cargo, type Line, type Backlog } from "./data"

function Destination({ j }: { j: Cargo }) {
  const { t } = useLang(),
    Icon = icons[j.mode]
  return (
    <div className="cp-wrap">
      <span className="cp-id">
        <Icon size={16} />
        {j.number}
      </span>
      <b>{j.customer_name}</b>
      <span>
        {j.origin} → {j.destination}
      </span>
      <small>
        {modeLabel(t, j)} · {nameOf(t, categories, j.category)}
      </small>
    </div>
  )
}
export function Pool({
  value,
  limit,
  toggle,
}: {
  value: Line[]
  limit: number
  toggle: (job: Cargo) => void
}) {
  const { t } = useLang()
  const [term, filter] = useState("")
  const [page, setPage] = useState(1)
  const selected = new Set(value.map((l) => l.job.id))
  const q = useDebounced(term)
  const jobs = useQuery<Backlog>(
    q === term ? "capacity?" + new URLSearchParams({ q, page: String(page) }) : null,
  )
  return (
    <section className="card cp-pool">
      <div className="cp-top">
        <h3>
          {t("待分配", "Eligible shipments")} {jobs.data?.total ?? ""}
        </h3>
        <button
          type="button"
          className="plain"
          onClick={jobs.retry}
          aria-label={t("刷新待选单票", "Refresh candidates")}
        >
          <RefreshCw size={15} />
        </button>
      </div>
      <div className="cp-search">
        <Search size={16} />
        <input
          type="search"
          value={term}
          maxLength={120}
          aria-label={t("筛选单票", "Find shipments")}
          placeholder={t("业务号、客户、地点或品名", "Job, customer, location or goods")}
          onChange={(e) => {
            filter(e.target.value)
            setPage(1)
          }}
        />
      </div>
      {!jobs.data ? (
        <Load error={jobs.error} retry={jobs.retry} />
      ) : (
        <>
          {jobs.data.rows.length === 0 && (
            <Empty
              action={
                q ? (
                  <button
                    className="btn"
                    onClick={() => {
                      filter("")
                      setPage(1)
                    }}
                  >
                    {t("清除筛选", "Clear search")}
                  </button>
                ) : (
                  <Link className="btn" to="/shipments">
                    {t("业务单", "Shipments")}
                  </Link>
                )
              }
            >
              {q
                ? t("没有匹配的单票", "No matching shipments")
                : t("暂无可申请配额的业务", "No jobs awaiting an allocation")}
            </Empty>
          )}
          <div className="cp-candidates">
            {jobs.data.rows.map((j) => (
              <button
                type="button"
                key={j.id}
                data-job={j.id}
                aria-pressed={selected.has(j.id)}
                disabled={!selected.has(j.id) && value.length >= limit}
                onClick={() => toggle(j)}
              >
                <div>
                  <Destination j={j} />
                  <p className="hint">{jobInfo(j, t)}</p>
                </div>
                {selected.has(j.id) ? <Check size={18} /> : <Plus size={17} />}
              </button>
            ))}
          </div>
          {jobs.data.total > 20 && (
            <Pager page={page} total={jobs.data.total} limit={20} onPage={setPage} />
          )}
        </>
      )}
    </section>
  )
}
export function Entry({
  value: l,
  update,
  remove,
}: {
  value: Line
  update: (patch: Partial<Line>) => void
  remove: () => void
}) {
  const { t } = useLang(),
    j = l.job
  const latest = [j.quote?.requested, j.quote?.estimated_on].filter((v): v is string => !!v).sort()[0]
  return (
    <section className="cp-entry">
      <header>
        <Destination j={j} />
        <button
          type="button"
          className="plain"
          onClick={remove}
          aria-label={t("移出 ", "Remove ") + j.number}
        >
          <X size={15} />
        </button>
      </header>
      <p className="hint">{jobInfo(j, t)}</p>
      {(j.quote || j.consol) && (
        <p className="hint">
          {j.quote && (
            <>
              {t("已报价", "Quoted")} · {j.quote.carrier} {latest}{" "}
            </>
          )}
          {j.consol && (
            <>
              {t("已集运", "Master")} · {j.consol.carrier} {j.consol.etd} → {j.consol.eta}
            </>
          )}
        </p>
      )}
      <div className="cp-settings">
        <label className="check">
          <input
            type="checkbox"
            checked={l.priority}
            onChange={(e) => update({ priority: e.target.checked })}
          />
          {t("优先安排", "Priority")}
        </label>
        <label>
          {t("交期", "Deliver by")}
          <input
            type="date"
            max={latest || "9999-12-31"}
            value={l.deadline}
            onChange={(e) => update({ deadline: e.target.value })}
          />
        </label>
        <Link className="link" to={"/shipments/" + j.id}>
          {t("单票", "Job")}
          <ChevronRight size={14} />
        </Link>
      </div>
    </section>
  )
}
