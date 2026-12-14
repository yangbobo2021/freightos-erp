// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { ArrowRight, ChevronLeft, ChevronRight, Search } from "lucide-react"
import { queryString, useApp, useDebounced, useLang, useQuery } from "./api"
import { commercial } from "./labels"
import type { Module } from "./work/types"
import type { Report } from "./metrics/data"
import { findDestinations, type Destination } from "./destinations"
import { Empty, Load, Modal } from "./ui"
import "./finder.css"

type Hit = {
  path: string
  title: [string, string]
  kind: string
  reference: string
  number: string
  label: string
  more: boolean
}

const pageSize = 40
export function Finder({ close, routes }: { close: () => void; routes: Destination[] }) {
  const { t } = useLang()
  const { workspace } = useApp()
  const [input, set] = useState("")
  const [section, setSection] = useState("")
  const [family, focus] = useState<Hit>()
  const [page, setPage] = useState(1)
  const [active, choose] = useState(0)
  const navigate = useNavigate()
  const jump = section === "go"
  const term = useDebounced(jump ? "" : input.trim())
  const ready = term && term === input.trim()
  const result = useQuery<Hit[]>(
    !jump && ready ? "search?" + queryString({ q: term, section, kind: family?.kind, page }) : null,
  )
  const boards = useQuery<Module[]>(jump ? "work" : null)
  const reports = useQuery<{ reports: Report[] }>(jump ? "performance?meta=1" : null)
  const available = jump && !boards.loading && !reports.loading && boards.data && reports.data
  const places = useMemo(
    () =>
      available && boards.data && reports.data
        ? findDestinations(routes, workspace.role, boards.data, reports.data.reports, t, input)
        : [],
    [available, boards.data, reports.data, routes, workspace.role, t, input],
  )
  const hits = jump
    ? places.slice((page - 1) * pageSize, page * pageSize)
    : (!result.loading && result.data) || []
  const more = new Map(hits.filter((v) => v.more).map((v) => [v.kind, v]))
  const control = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  // Wait until the native dialog is modal before moving focus out of the page.
  useLayoutEffect(() => {
    control.current?.focus({ preventScroll: true })
  }, [])
  useEffect(() => {
    list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" })
  }, [active, result.data, page, places])
  function move(row?: Hit, p = 1) {
    focus(row)
    setPage(p)
    choose(0)
    control.current?.focus()
  }
  const tabs = [
    ["", t("全部", "All")],
    ["go", t("找功能", "Go to")],
    ["freight", t("运输", "Freight")],
    ["records", t("业务资料", "Records")],
    ...(commercial.includes(workspace.role) ? [["money", t("商务与财务", "Commercial")]] : []),
  ]
  return (
    <Modal size="finder" title={t("全局搜索", "Search workspace")} close={close}>
      <div className="search-line">
        <Search size={20} />
        <input
          ref={control}
          role="combobox"
          aria-expanded={!!hits.length}
          aria-autocomplete="list"
          aria-controls="finder-hits"
          aria-activedescendant={hits[active] ? "finder-hit-" + active : undefined}
          aria-label={jump ? t("查找功能", "Find a workflow") : t("查找业务", "Find records")}
          placeholder={
            jump
              ? t("输入作业、报表或指标名称…", "Enter a workflow, report or measure…")
              : t(
                  "输入编号、客户、航班，或输入 > 找功能",
                  "Reference, client, flight, or > to find a workflow",
                )
          }
          maxLength={100}
          value={input}
          onChange={(e) => {
            const value = e.target.value
            if (!jump && /^[>＞]/.test(value)) {
              setSection("go")
              set(value.slice(1).trimStart())
            } else set(value)
            move()
          }}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing || !hits.length) return
            if (e.key === "ArrowUp" || e.key === "ArrowDown") {
              e.preventDefault()
              choose((active + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length)
            } else if (e.key === "Enter" && hits[active]) {
              e.preventDefault()
              navigate(hits[active].path)
              close()
            }
          }}
        />
      </div>
      <div className="find-tabs">
        {tabs.map(([id, name]) => (
          <button
            key={id}
            aria-pressed={section === id}
            onClick={() => {
              setSection(id)
              move()
            }}
          >
            {name}
          </button>
        ))}
      </div>
      {jump && places.length > pageSize && (
        <div className="find-pages">
          <span>{t("匹配 " + places.length + " 项", places.length + " results")}</span>
          <span>
            {page} / {Math.ceil(places.length / pageSize)}
          </span>
          <button
            aria-label={t("上一页", "Previous page")}
            disabled={page < 2}
            onClick={() => move(undefined, page - 1)}
          >
            <ChevronLeft size={16} />
          </button>
          <button
            aria-label={t("下一页", "Next page")}
            disabled={page * pageSize >= places.length}
            onClick={() => move(undefined, page + 1)}
          >
            <ChevronRight size={16} />
          </button>
        </div>
      )}
      {family && (
        <div className="find-pages">
          <button onClick={() => move()}>
            <ChevronLeft size={15} />
            {t(...family.title)}
          </button>
          <span>{t("第 " + page + " 页", "Page " + page)}</span>
          <button
            aria-label={t("上一页", "Previous page")}
            disabled={page < 2}
            onClick={() => move(family, page - 1)}
          >
            <ChevronLeft size={16} />
          </button>
          <button
            aria-label={t("下一页", "Next page")}
            disabled={!more.size}
            onClick={() => move(family, page + 1)}
          >
            <ChevronRight size={16} />
          </button>
        </div>
      )}
      <div
        className="hits"
        ref={list}
        id="finder-hits"
        role="listbox"
        aria-label={t("搜索结果", "Results")}
      >
        {hits.map((r, i) => {
          const caption = [...new Set([r.reference, r.label].filter((s) => s && s !== r.number))].join(
            " · ",
          )
          return (
            <Link
              key={r.path}
              role="option"
              aria-selected={active === i}
              id={"finder-hit-" + i}
              to={r.path}
              onClick={close}
              onFocus={() => choose(i)}
              onMouseMove={() => choose(i)}
            >
              <span>{t(...r.title)}</span>
              <div>
                <b>{r.number}</b>
                {caption && <small title={caption}>{caption}</small>}
              </div>
              <ArrowRight size={16} />
            </Link>
          )
        })}
      </div>
      {jump &&
        !hits.length &&
        (boards.error || reports.error ? (
          <Load
            error={
              boards.error
                ? t("无法获取业务目录。", "Could not load workflows.")
                : t("无法获取报表目录。", "Could not load reports.")
            }
            retry={() => {
              if (boards.error) boards.retry()
              if (reports.error) reports.retry()
              control.current?.focus()
            }}
          />
        ) : !available ? (
          <Load />
        ) : (
          <Empty>{t("没有匹配的功能", "No matching workflows")}</Empty>
        ))}
      {!jump &&
        !hits.length &&
        (result.error || result.loading || (input.trim() && !ready) ? (
          <Load {...result} />
        ) : (
          <Empty>
            {term
              ? t("没有匹配结果", "No matches")
              : t(
                  "支持带空格的主单号。找作业或指标时，选「找功能」。",
                  "Spaces in AWBs are fine. Use Go to for workflows and measures.",
                )}
          </Empty>
        ))}
      {!family && !!more.size && (
        <div className="find-more">
          <span>{t("更多结果", "More")}</span>
          {[...more.values()].map((r) => (
            <button className="link" key={r.kind} onClick={() => move(r)}>
              {t(...r.title)}
            </button>
          ))}
        </div>
      )}
      <div className="find-foot">
        <div role="status">
          {hits.length ? t("显示 " + hits.length + " 条", hits.length + " shown") : null}
        </div>
        <span>
          <kbd>↑</kbd> <kbd>↓</kbd> {t("选择", "Select")}
        </span>
        <span>
          <kbd>↵</kbd> {t("打开", "Open")}
        </span>
        <span>
          <kbd>Esc</kbd> {t("退出", "Close")}
        </span>
      </div>
    </Modal>
  )
}
