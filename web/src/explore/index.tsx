// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useEffect } from "react"
import { useSearchParams } from "react-router-dom"
import { Library, loaded, type Opened } from "./library"
import {
  Download,
  RefreshCw,
  Columns3,
  Filter,
  ChartNoAxesCombined,
  History,
  Calculator,
  Table2,
  PanelsTopLeft,
  ChartColumn,
  RotateCcw,
  Sparkles,
  Info,
} from "lucide-react"
import { useApp, useLang, useQuery, saveBlob } from "../api"
import { Heading, Load, Flag } from "../ui"
import { useDesk } from "../companion/view"
import type { Pair, View } from "../companion/types"
import { pointer, definition, projected, type Answer, type Catalogue, type Subject } from "./data"
import { Chips } from "./filters"
import { Concepts } from "./concepts"
import { Controls, type Menu } from "./tools"
import { Rollup } from "./chart"
import { Scope, Records } from "./records"
import "./style.css"

type Cursor = { id: string; page: number; missing: boolean; digest?: string }
function useResult(view: View) {
  const { api, revision, workspace, notice } = useApp(),
    { showRows } = useDesk()
  const [tick, retry] = useState(0),
    [last, set] = useState<{ hash: string; answer?: Answer; error?: string }>()
  const [cursor, choose] = useState<Cursor>()
  const [downloading, wait] = useState(false)
  const key = JSON.stringify({ ...definition(view), library: view.library })
  const ref = view.library
  const id = [workspace.id, workspace.role, revision, tick, key].join("|")
  const active = cursor?.id === id ? cursor : undefined
  const page = active?.page || 1,
    missing = !!active?.missing,
    digest = active?.digest
  const hash = [id, page, missing, digest].join(":")
  const answer = hash === last?.hash ? last.answer : undefined
  const error = hash === last?.hash ? last.error : undefined
  useEffect(() => {
    const ctrl = new AbortController()
    const timer = setTimeout(
      () =>
        (ref?.snapshot
          ? api<Answer>(
              "views/library/" +
                ref.uid +
                "?snapshot=" +
                ref.snapshot +
                "&page=" +
                page +
                "&sample=" +
                (missing ? "missing" : "matched"),
              { signal: ctrl.signal },
            )
          : api<Answer>("explore", {
              data: { view: JSON.parse(key), page, sample: missing ? "missing" : "matched", digest },
              signal: ctrl.signal,
            })
        )
          .then((answer) => {
            if (!ctrl.signal.aborted) set({ hash, answer })
          })
          .catch((e) => {
            if (!ctrl.signal.aborted) set({ hash, error: e.message })
          }),
      100,
    )
    return () => {
      clearTimeout(timer)
      ctrl.abort()
    }
  }, [api, hash])
  useEffect(() => {
    if (view.kind) showRows(view.kind, answer?.rows.map(pointer) || [])
  }, [answer, showRows, view.kind])
  function refresh() {
    retry((x) => x + 1)
  }
  function move(page: number, next = missing) {
    choose({ id, page, missing: next, digest: answer?.digest })
  }
  async function download() {
    if (!answer) return
    wait(true)
    try {
      const blob = await api<Blob>("explore", {
        data: { export: "xlsx", digest: answer.digest, view: { ...answer.view, library: ref } },
        download: true,
      })
      saveBlob(blob, "Portfold-" + view.kind + "-" + answer.digest.slice(0, 10) + ".xlsx")
    } catch (e) {
      notice((e as Error).message, true)
    } finally {
      wait(false)
    }
  }
  return { answer, error, move, refresh, download, downloading }
}

function Board({
  subject,
  all,
  current,
  again,
}: {
  subject: Subject
  all: Subject[]
  current?: Opened
  again: () => void
}) {
  const { t } = useLang(),
    { view, go, change } = useDesk(),
    { workspace, ask } = useApp()
  const { answer, error, refresh, move, download, downloading } = useResult(view)
  const [mode, set] = useState<Menu>()
  const [last, back] = useState<View>()
  const fields = projected(subject, all, answer?.fields)
  const [showNote, describe] = useState(false)
  const d = view.definition
  const frozen = !!view.library?.snapshot
  function update(next: Partial<View>) {
    if (frozen) return
    back(view)
    change({ ...view, ...next, visible: undefined, route: "/explore" })
  }
  function reset(kind: string) {
    back(view)
    go({ kind, route: "/explore" })
    set(undefined)
  }
  const tools = { view, subject, all, fields, update }
  const buttons: [Menu, typeof Filter, Pair][] = [
    ["filter", Filter, ["筛选", "Filters"]],
    ["columns", Columns3, ["列", "Columns"]],
    ["group", ChartNoAxesCombined, ["分组与指标", "Group & measure"]],
    ["time", History, ["时间与汇率", "Date & rates"]],
    ["calc", Calculator, ["计算列", "Calculate"]],
  ]
  const layouts: [View["layout"], typeof Filter, Pair][] = [
    ["table", Table2, ["表格", "Table"]],
    ["cards", PanelsTopLeft, ["卡片", "Cards"]],
    ["chart", ChartColumn, ["图表", "Chart"]],
  ]
  return (
    <div className="ex-page">
      <Heading
        title={t("业务视图", "Business views")}
        subtitle={
          <>
            <span>{workspace.name}</span>
            <span>{workspace.time_zone}</span>
          </>
        }
        actions={
          <>
            <button className="btn" onClick={refresh}>
              <RefreshCw size={15} />
              {t("刷新", "Refresh")}
            </button>
            <button className="btn" onClick={download} disabled={!answer || downloading || frozen}>
              <Download size={15} />
              {t("导出全量", "Export all")}
            </button>
            <button className="btn ai" onClick={() => ask()}>
              <Sparkles size={16} />
              {t("用语言调整", "Ask assistant")}
            </button>
          </>
        }
      />
      <div className="ex-panel">
        <Library answer={answer} current={current} again={again} />
        <Concepts tools={tools} answer={answer} refresh={refresh} />
        {!frozen && (
          <>
            <div className="ex-bar">
              <select
                className="ex-kind"
                value={subject.key}
                aria-label={t("业务对象", "Business object")}
                onChange={(e) => reset(e.target.value)}
              >
                {all.map((s) => (
                  <option key={s.key} value={s.key}>
                    {t(...s.title)}
                  </option>
                ))}
              </select>
              <div className="ex-options">
                {buttons
                  .filter(([key]) => key !== "time" || !view.definition?.concept)
                  .map(([key, Icon, pair]) => (
                    <button
                      key={key}
                      className="plain"
                      aria-expanded={mode === key}
                      onClick={() => set(mode === key ? undefined : key)}
                    >
                      <Icon size={15} />
                      {t(...pair)}
                    </button>
                  ))}
              </div>
              <div className="ex-line ex-end">
                {last && (
                  <button
                    className="icon"
                    aria-label={t("撤销视图调整", "Undo view change")}
                    title={t("撤销视图调整", "Undo view change")}
                    onClick={() => {
                      go(last)
                      back(undefined)
                    }}
                  >
                    <RotateCcw />
                  </button>
                )}
                <div className="ex-switch">
                  {layouts.map(([key, Icon, pair]) => (
                    <button
                      className="icon"
                      key={key}
                      aria-pressed={(view.layout || "table") === key}
                      aria-label={t(...pair)}
                      title={t(...pair)}
                      onClick={() => {
                        update({ layout: key })
                        if (key === "chart" && !view.group?.length) set("group")
                      }}
                    >
                      <Icon />
                    </button>
                  ))}
                </div>
              </div>
            </div>
            {mode && <Controls {...tools} close={() => set(undefined)} result={answer} mode={mode} />}
            <Chips {...tools} />
          </>
        )}
        {frozen && answer && (
          <div inert>
            <Chips {...tools} view={answer.view} />
          </div>
        )}
        {view.selected?.length ? (
          <div className="ex-chosen">
            {t("已选 ", "Selected ")}
            {view.selected.length}
            <button
              className="plain link"
              onClick={() => change({ ...view, selected: [], evidence: [] })}
            >
              {t("清空选择", "Clear selection")}
            </button>
            <button
              className="plain link"
              onClick={() => {
                change({ ...view, evidence: view.selected })
                ask()
              }}
            >
              {t("核对选中记录", "Inspect selection")}
            </button>
          </div>
        ) : null}
        {error ? (
          <div className="ex-failure">
            <Flag danger>{error}</Flag>
            <div className="ex-line">
              <button className="btn" onClick={refresh}>
                {t("刷新范围", "Reload scope")}
              </button>
              <button className="btn" onClick={() => reset(subject.key)}>
                {t("恢复标准视图", "Standard view")}
              </button>
            </div>
          </div>
        ) : !answer ? (
          <Load />
        ) : (
          <>
            <Scope data={answer} switchTo={(missing) => move(1, missing)} />
            <div className="ex-caption">
              <span>
                {answer.sample === "missing"
                  ? t("待补依据", "Missing evidence")
                  : t("命中明细", "Matched records")}
              </span>
              {d?.as_of && <span>{t("历史版本", "Historical")}</span>}
              {answer.basis.valuation && (
                <span>{answer.basis.valuation.number + " · V" + answer.basis.valuation.version}</span>
              )}
              <button className="plain" aria-expanded={showNote} onClick={() => describe(!showNote)}>
                <Info size={14} />
                {t("数据口径", "Definitions")}
              </button>
            </div>
            {showNote && (
              <div className="ex-notes">
                <p>
                  {t(...subject.proof)} · {answer.basis.at || answer.basis.day} · {answer.basis.timezone}
                </p>
                {answer.fields
                  .filter((f) => !!f.note)
                  .map((f) => (
                    <p key={f.key}>
                      <strong>{t(...f.title)}</strong> {t(...f.note!)}
                    </p>
                  ))}
                <p>
                  {t(
                    "每条记录只计一次。缺证原因可能重叠，金额按币种分别汇总。",
                    "Each row counts once. Reasons can overlap. Money is grouped by currency.",
                  )}
                </p>
                <code>{answer.digest}</code>
              </div>
            )}
            {answer.sample === "matched" && <Rollup update={update} data={answer} />}
            <Records
              key={answer.digest + answer.sample}
              data={answer}
              view={view}
              update={update}
              page={(n) => move(n)}
            />
          </>
        )}
      </div>
    </div>
  )
}
export default function Explore() {
  const { view, go } = useDesk(),
    { t } = useLang()
  const meta = useQuery<Catalogue>("semantics")
  const [params] = useSearchParams()
  const uid = params.get("saved")
  const valid = uid && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(uid)
  const snap = Number(params.get("snapshot")) || undefined
  const saved = useQuery<Opened>(valid ? "views/library/" + uid : null)
  const subject = meta.data?.subjects.find((s) => s.key === view.kind)
  useEffect(() => {
    if (!uid && !view.kind) go({ kind: "shipments", route: "/explore" }, true)
    if (
      saved.data &&
      uid === saved.data.uid &&
      (!view.kind || view.library?.uid !== uid || view.library?.snapshot !== snap)
    )
      go(loaded(saved.data, snap), true)
  }, [view.kind, view.library?.uid, view.library?.snapshot, go, uid, snap, saved.data])
  if (uid && (!valid || saved.error))
    return (
      <Flag danger>
        {saved.error || t("视图链接无效。", "Invalid view link.")}
        <button className="plain link" onClick={() => go({ kind: "shipments", route: "/explore" })}>
          {t("打开标准视图", "Standard view")}
        </button>
      </Flag>
    )
  if (uid && (!saved.data || view.library?.uid !== uid)) return <Load />
  if (!meta.data || !view.kind) return <Load error={meta.error} retry={meta.retry} />
  if (!subject)
    return (
      <Flag danger>
        {t("当前岗位无法读取此视图。", "This view is unavailable for your role.")}{" "}
        <button className="plain link" onClick={() => go({ kind: "shipments", route: "/explore" })}>
          {t("打开单票视图", "Open shipments")}
        </button>
      </Flag>
    )
  return (
    <Board
      key={subject.key + (uid || "")}
      subject={subject}
      all={meta.data.subjects}
      current={saved.data}
      again={saved.retry}
    />
  )
}
