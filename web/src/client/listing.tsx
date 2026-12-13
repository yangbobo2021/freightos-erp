// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type ReactNode } from "react"
import { Link, useLocation, useSearchParams } from "react-router-dom"
import { ArrowLeft, Search, RefreshCw } from "lucide-react"
import { useLang } from "../api"
import { Pager } from "../ui"
import { type Vocabulary } from "../movement"
import { usePortal } from "./runtime"

export type Listing<T> = {
  count: number
  counts: Record<string, number>
  page: number
  pages: number
  results: T[]
}

export function useFilters() {
  const [params, set] = useSearchParams()
  function select(key: string, value: string) {
    // Browser history updates before the router completes its transition.
    // A second filter can change in that gap. Preserve the first submission.
    const next = new URLSearchParams(window.location.search)
    if (key !== "page") next.delete("page")
    if (!value || (key === "page" && value === "1")) next.delete(key)
    else next.set(key, value)
    set(next, { replace: true })
  }
  return {
    params,
    select,
    query: params.size ? "?" + params.toString() : "",
    reset: () => set(new URLSearchParams(), { replace: true }),
  }
}

export function PageTitle({
  title,
  context,
  actions,
  back,
}: {
  title: string
  context?: string
  actions?: ReactNode
  back?: [string, string]
}) {
  const { t } = useLang(),
    { grant, refresh } = usePortal()
  const { search } = useLocation()
  return (
    <div className="portal-heading">
      <div>
        {back ? (
          <Link className="link" to={back[0] + search}>
            <ArrowLeft size={14} />
            {back[1]}
          </Link>
        ) : (
          <small>{context || grant.customer}</small>
        )}
        <h1>{title}</h1>
      </div>
      <div className="actions">
        {actions}
        <button className="btn" onClick={refresh}>
          <RefreshCw size={15} />
          {t("刷新", "Refresh")}
        </button>
      </div>
    </div>
  )
}

export function SearchField({ label }: { label: string }) {
  const { params, select } = useFilters(),
    { t } = useLang()
  return (
    <form
      className="client-search"
      role="search"
      onSubmit={(e) => {
        e.preventDefault()
        select("q", String(new FormData(e.currentTarget).get("q") || "").trim())
      }}
    >
      <input
        type="search"
        aria-label={label}
        name="q"
        maxLength={120}
        placeholder={label}
        key={params.get("q") || ""}
        defaultValue={params.get("q") || ""}
        onChange={(e) => {
          if (!e.target.value && params.has("q")) select("q", "")
        }}
      />
      <button type="submit" aria-label={t("搜索", "Search")}>
        <Search size={17} />
      </button>
    </form>
  )
}
export function Filter({ label, name, choices }: { name: string; label: string; choices: Vocabulary }) {
  const { params, select } = useFilters(),
    { t } = useLang()
  return (
    <select
      name={name}
      aria-label={label}
      value={params.get(name) || ""}
      onChange={(e) => select(name, e.target.value)}
    >
      <option value="">{label}</option>
      {Object.entries(choices).map(([k, v]) => (
        <option key={k} value={k}>
          {t(...v)}
        </option>
      ))}
    </select>
  )
}
export function Views({
  views,
  counts,
  start = "all",
}: {
  views: Vocabulary
  counts?: Record<string, number>
  start?: string
}) {
  const { params, select } = useFilters(),
    { t } = useLang()
  return (
    <div className="client-views">
      {Object.entries(views).map(([k, v]) => (
        <button
          key={k}
          aria-pressed={(params.get("view") || start) === k}
          onClick={() => select("view", k === start ? "" : k)}
        >
          {t(...v)}
          <span>{counts?.[k] ?? "·"}</span>
        </button>
      ))}
    </div>
  )
}
export function Pages({ data }: { data: Listing<unknown> }) {
  const { select } = useFilters()
  if (data.pages <= 1 && data.page === 1) return null
  return (
    <Pager
      page={data.page}
      total={data.count}
      limit={20}
      onPage={(p) => {
        select("page", String(Math.min(p, data.pages || 1)))
        window.scrollTo(0, 0)
      }}
    />
  )
}
export function Reset() {
  const { t } = useLang(),
    { params, reset } = useFilters()
  return params.size > 0 ? (
    <button type="button" className="link" onClick={reset}>
      {t("清空筛选", "Clear filters")}
    </button>
  ) : null
}
