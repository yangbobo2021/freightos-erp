// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Fragment, useEffect, useRef, useState } from "react"
import { useSearchParams } from "react-router-dom"
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Files,
  ListFilter,
  Paperclip,
  RefreshCw,
} from "lucide-react"
import { useApp, useLang, useQuery } from "./api"
import { money, nouns, stages, states } from "./labels"
import type { Job, Kind } from "./types"
import { Flag, Load } from "./ui"
import { Evidence, instant, term } from "./companion/facts"
import type { Pair, Pointer } from "./companion/types"
import { useDesk } from "./companion/view"
import "./companion/panel.css"
import "./jobproof.css"

const sections: Record<string, Pair> = {
  source: ["委托与建票", "Intake"],
  pricing: ["比价与方案", "Pricing & plans"],
  documents: ["货物与单证", "Cargo & documents"],
  freight: ["订舱与装运", "Booking & loading"],
  transit: ["在途与异常", "Transit & issues"],
  delivery: ["交接与签收", "Delivery"],
  accounting: ["费用与账单", "Charges & bills"],
  cash: ["收付与核销", "Settlement"],
  review: ["运营复盘", "Review"],
}
const scope = {
  job: ["本票", "This job"],
  master: ["主单或共用", "Master or shared"],
  document: ["整张单据", "Whole document"],
  reference: ["关联依据", "Reference"],
} satisfies Record<string, Pair>
type Row = Required<Pointer> & {
  caption: string
  detail: string
  state: string
  section: string
  files: number
  disposed: number
  scope: keyof typeof scope
  amount: string | null
  direction: string | null
  currency: string | null
  revision: number | null
  actor?: string
  at?: string
}
type Chain = {
  version: number
  total: number
  with_files: number
  sections: Record<string, number>
  page: number
  limit: number
  count: number
  results: Row[]
  stamp: string
}
const key = (r: Pointer) => r.kind + "." + r.id
const pointer = (r: Row) => ({ kind: r.kind, id: r.id, version: r.version })

function Label({ row }: { row: Row }) {
  const { t, lang } = useLang(),
    { workspace } = useApp()
  const title = Object.hasOwn(nouns, row.kind) ? nouns[row.kind as Kind] : term(row.kind)
  const label =
    row.kind === "milestones" && Object.hasOwn(stages, row.caption)
      ? t(...stages[row.caption])
      : row.caption
  const translated = row.kind === "shipments" ? stages : states
  const status =
    row.kind === "payments" && row.detail
      ? t("已冲销", "Reversed")
      : Object.hasOwn(translated, row.state)
        ? t(...translated[row.state])
        : row.state
  return (
    <>
      <span className="jp-kind">
        <b>{t(...title)}</b>
        {row.scope !== "job" && <small>{t(...scope[row.scope])}</small>}
        {row.files > 0 && (
          <small className="jp-file">
            <Paperclip size={12} />
            {row.files}
          </small>
        )}
      </span>
      <span className="jp-caption">
        <strong>{label || "#" + row.id}</strong>
        {status && <span>{status}</span>}
      </span>
      {row.detail && row.detail !== label && <span className="jp-hint">{row.detail}</span>}
      {row.amount && row.currency && (
        <b className="jp-money">
          {row.direction === "AR" ? t("应收", "AR") : t("应付", "AP")} · {row.currency}{" "}
          {money(row.amount, row.currency)}
        </b>
      )}
      {row.disposed > 0 && (
        <span className="jp-alert">
          {t("原件已处置", "Originals disposed")} · {row.disposed}
        </span>
      )}
      <small>
        {row.revision && row.at ? (
          <>
            v{row.version} · {row.actor} · {instant(row.at, workspace.time_zone, lang)}
          </>
        ) : (
          t("尚无可还原的版本", "No retained revision")
        )}
      </small>
    </>
  )
}
type ListProps = { job: Job; section: string; files: boolean; pick: string }

export default function JobProof({ job }: { job: Job }) {
  const [params] = useSearchParams()
  const files = params.get("files") === "1",
    requested = params.get("section") || ""
  const section = Object.hasOwn(sections, requested) ? requested : ""
  return (
    <ProofList
      key={section + "." + files}
      job={job}
      section={section}
      files={files}
      pick={params.get("pick") || ""}
    />
  )
}

function ProofList({ job, section, files, pick }: ListProps) {
  const { t } = useLang(),
    { refresh } = useApp()
  const [, setParams] = useSearchParams()
  const { change, view } = useDesk()
  // A saved task stores the authorized identity, never a stale page or a cursor.
  const [cursor, locate] = useState(() => (pick ? "&focus=" + encodeURIComponent(pick) : ""))
  const { data, error, loading, retry } = useQuery<Chain>(
    "evidence/shipments/" +
      job.id +
      "/chain?files=" +
      (files ? "1" : "0") +
      "&section=" +
      section +
      cursor,
  )
  const current = data?.results.find((r) => key(r) === pick)
  const record = current || data?.results[0]
  const pane = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const back = useRef("")
  const opening = useRef("")
  useEffect(() => {
    if (!data || loading) return
    if (pick && !current) {
      locate("&focus=" + encodeURIComponent(pick))
      return
    }
    if (!pick && back.current && list.current) {
      const previous = list.current.querySelector<HTMLElement>('[data-identity="' + back.current + '"]')
      back.current = ""
      previous?.focus()
    }
    if (current) {
      const prev = view.evidence?.[0]
      if (!prev || key(prev) !== pick) change({ ...view, evidence: [pointer(current)] })
      const active = list.current?.querySelector<HTMLElement>('[aria-current="true"]')
      if (
        active &&
        list.current &&
        (active.offsetTop < list.current.scrollTop ||
          active.offsetTop + active.offsetHeight > list.current.scrollTop + list.current.clientHeight)
      ) {
        list.current.scrollTop = active.offsetTop
      }
      if (pane.current && opening.current === pick) {
        opening.current = ""
        pane.current.scrollTop = 0
        pane.current.focus({ preventScroll: true })
        const top = pane.current.getBoundingClientRect().top
        if (top < 64 || top > innerHeight * 0.45) pane.current.scrollIntoView({ block: "start" })
      }
    }
  }, [change, view, current, data, loading, pick])
  function go(group = "", originals = files, target = "") {
    const values: Record<string, string> = { tab: "proof" }
    if (group) values.section = group
    if (originals) values.files = "1"
    if (target) values.pick = target
    setParams(values, { replace: true })
  }
  function reset() {
    locate("")
    go("", false)
    refresh()
    if (error) retry()
  }
  function show(r: Row) {
    opening.current = key(r)
    go(section, files, key(r))
  }
  function clear() {
    if (current) back.current = key(current)
    go(section)
  }
  function page(n: number) {
    go(section)
    locate("&page=" + n + "&stamp=" + data!.stamp)
  }
  const title = t("本票业务凭据", "Shipment evidence")
  if (error || (data && data.version !== job.version && !loading))
    return (
      <section className="card jp-missing">
        <Flag danger>
          {error || t("单票已变更，请刷新后核对。", "Shipment changed. Refresh the list to review.")}
        </Flag>
        <button className="btn" onClick={reset}>
          <RefreshCw size={14} />
          {t("刷新凭据清单", "Refresh evidence")}
        </button>
      </section>
    )
  if (!data || loading) return <Load />
  const pages = Math.ceil(data.count / data.limit)
  return (
    <section className="job-proof card" aria-label={title} data-selected={!!current}>
      <header>
        <h2>
          <Files size={18} />
          {title}
          <span>{data.total}</span>
        </h2>
        <div className="actions">
          <button type="button" className="btn tiny" aria-pressed={files} onClick={() => go("", !files)}>
            <ListFilter size={15} />
            {t("仅含原件", "With originals")} · {data.with_files}
          </button>
          <button type="button" className="plain link" onClick={reset}>
            <RefreshCw size={14} />
            {t("刷新", "Refresh")}
          </button>
        </div>
      </header>
      <nav aria-label={t("按业务环节筛选", "Filter by stage")}>
        {["", ...Object.keys(sections).filter((k) => data.sections[k])].map((k) => (
          <button type="button" key={k} aria-pressed={k === section} onClick={() => go(k)}>
            {k ? t(...sections[k]) : t("全部", "All")}{" "}
            <span>{k ? data.sections[k] : files ? data.with_files : data.total}</span>
          </button>
        ))}
      </nav>
      {record ? (
        <div className="jp-body">
          <div className="jp-list">
            <div className="jp-options" ref={list} tabIndex={-1}>
              {data.results.map((r, i) => (
                <Fragment key={key(r)}>
                  {r.section !== data.results[i - 1]?.section && <h3>{t(...sections[r.section])}</h3>}
                  <button
                    type="button"
                    data-identity={key(r)}
                    aria-current={key(r) === key(record) ? "true" : undefined}
                    onClick={() => show(r)}
                  >
                    <span className="jp-data">
                      <Label row={r} />
                    </span>
                    <ChevronRight size={16} />
                  </button>
                </Fragment>
              ))}
            </div>
            {pages > 1 && (
              <div className="jp-pages">
                <button
                  className="btn tiny"
                  disabled={data.page === 1}
                  onClick={() => page(data.page - 1)}
                >
                  <ChevronLeft size={14} />
                  {t("上一页", "Previous")}
                </button>
                <span>
                  {data.page} / {pages}
                </span>
                <button
                  className="btn tiny"
                  disabled={data.page >= pages}
                  onClick={() => page(data.page + 1)}
                >
                  {t("下一页", "Next")}
                  <ChevronRight size={14} />
                </button>
              </div>
            )}
          </div>
          <div className="jp-pane" tabIndex={-1} ref={pane}>
            <div className="jp-back">
              <button className="plain link" onClick={clear}>
                <ArrowLeft size={15} />
                {t("返回清单", "Back to list")}
              </button>
              <small>{t(...sections[record.section])}</small>
            </div>
            <Detail key={key(record)} row={record} />
          </div>
        </div>
      ) : (
        <p className="jp-empty">
          {t("当前可见的业务中没有留存原件。", "No retained originals in the visible records.")}
        </p>
      )}
    </section>
  )
}

function Detail({ row }: { row: Row }) {
  const { t } = useLang(),
    { ask } = useApp()
  const [trail, set] = useState<Pointer[]>([])
  const target = trail.at(-1) || pointer(row)
  const top = useRef<HTMLDivElement>(null)
  function follow(next: Pointer[]) {
    set(next)
    top.current?.scrollIntoView({ block: "nearest" })
  }
  return (
    <>
      <div className="jp-note" ref={top}>
        {trail.length ? (
          <>
            <button className="plain link" onClick={() => follow(trail.slice(0, -1))}>
              <ArrowLeft size={14} />
              {t("上一级凭据", "Previous source")}
            </button>
            <span>{t("关联记录，范围可能超出本票。", "Related record. May include other jobs.")}</span>
          </>
        ) : (
          <>
            <strong>{t(...scope[row.scope])}</strong>
            {row.scope === "document"
              ? t(
                  "整单可能涵盖其他单票。核对本票金额请看账单行或核销。",
                  "May cover other jobs. Use the bill lines or allocations for this job’s amount.",
                )
              : row.scope === "master"
                ? t(
                    "此处为共用记录，货量可能包括其他分单。",
                    "Shared record. Quantities can include other houses.",
                  )
                : row.scope === "reference"
                  ? t("供核对决策或原始往来。", "Supporting decision or correspondence.")
                  : t(
                      "核对下方原始资料、版本与操作记录。",
                      "Review source material, revisions and operations below.",
                    )}
          </>
        )}
      </div>
      <Evidence
        key={key(target)}
        target={target}
        follow={(next) => follow([...trail, next])}
        resume={(resume) => ask({ resume })}
      />
    </>
  )
}
