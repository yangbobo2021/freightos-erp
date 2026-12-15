// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState, type ReactNode } from "react"
import {
  ArrowLeft,
  BookmarkCheck,
  ChevronLeft,
  History,
  Maximize2,
  Minimize2,
  PanelRightClose,
  Plus,
  Sparkles,
  X,
} from "lucide-react"
import { useApp, useLang } from "../api"
import { Flag } from "../ui"
import { Compared, Evidence, term } from "./facts"
import { History as HistoryList, Work } from "./work"
import { useDesk } from "./view"
import type { Pointer, Thread, Tab, Pair } from "./types"
import type { TaskSession } from "./useTask"
import "./panel.css"

const tabs: Record<Tab, Pair> = {
  chat: ["对话", "Chat"],
  work: ["办理", "Work"],
  evidence: ["证据", "Sources"],
  history: ["记录", "History"],
}
type Props = {
  task: TaskSession
  busy: boolean
  children: ReactNode
  close: () => void
  collapse: () => void
  resume: (item?: Thread) => void
  hidden: boolean
}
export function Frame({ task, busy, children, close, collapse, resume, hidden }: Props) {
  const { t } = useLang(),
    { workspace } = useApp()
  const { width, resize, view, change } = useDesk()
  const [full, expand] = useState(false)
  const [trail, set] = useState<Pointer[]>([])
  const [loading, wait] = useState(false)
  const { tab, show, thread } = task
  const target = trail.at(-1) || view.evidence?.[0] || view.selected?.[0] || thread?.references[0]
  const body = useRef<HTMLDivElement>(null)
  const locks = busy || loading
  const origin = useRef<{ x: number; width: number } | null>(null)
  const title = t("港序助手", "Portfold assistant")
  useEffect(() => {
    if (body.current) body.current.scrollTop = 0
  }, [tab, target?.kind, target?.id])
  useEffect(() => {
    set([])
  }, [thread?.uid, view.route, view.evidence])
  useEffect(() => {
    if (view.evidence?.length && view.filters?.tab !== "proof") show("evidence")
  }, [view.evidence, view.filters?.tab])
  useEffect(() => {
    if (hidden) return
    // A quick action can remove its own button. The focus then returns to the page.
    const dismiss = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented || event.repeat || event.isComposing) return
      if (document.querySelector('dialog[open], [aria-modal="true"]:not([hidden]), .menu-dismiss'))
        return
      event.preventDefault()
      if (full) expand(false)
      else close()
    }
    window.addEventListener("keydown", dismiss)
    return () => window.removeEventListener("keydown", dismiss)
  }, [hidden, full, close])
  async function load(uid?: string, reset = false) {
    wait(true)
    try {
      if (uid) {
        const item = await task.restore(uid, reset)
        resume(item)
        show(
          item.proposal ||
            item.draft.action ||
            item.steps.length ||
            item.turns.at(-1)?.kind === "handoff"
            ? "work"
            : "chat",
        )
      } else {
        if (!reset) await task.flush()
        task.clear()
        resume()
      }
    } catch (e) {
      task.fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function see(ref: Pointer) {
    const record = { kind: ref.kind, id: ref.id, version: ref.version }
    change({ ...view, evidence: [record] })
    show("evidence")
  }
  function choose(next: Tab) {
    show(next)
    if (next === "history" || next === "work") void task.flush().catch(() => {})
  }
  const summary = thread?.references.filter((record) => record.changed) || []
  return (
    <aside
      role="dialog"
      aria-modal="false"
      aria-label={title}
      hidden={hidden}
      className={"assistant pf-side" + (full ? " pf-full" : "")}
    >
      <div
        role="separator"
        tabIndex={0}
        aria-orientation="vertical"
        aria-valuemin={352}
        aria-valuemax={720}
        aria-valuenow={width}
        className="pf-resize"
        aria-label={t("调整助手宽度", "Resize assistant")}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId)
          origin.current = { x: e.clientX, width: e.currentTarget.parentElement?.offsetWidth || width }
        }}
        onPointerMove={(e) => {
          const start = origin.current
          if (start && e.currentTarget.hasPointerCapture(e.pointerId))
            resize(start.width + start.x - e.clientX)
        }}
        onLostPointerCapture={() => {
          origin.current = null
        }}
        onDoubleClick={() => resize(432)}
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
            resize(width + (e.key === "ArrowLeft" ? 24 : -24))
            e.preventDefault()
          }
        }}
      />
      <header className="pf-head">
        <div className="pf-assistant-title">
          <span>
            <Sparkles size={17} />
          </span>
          <div>
            <h2>{title}</h2>
            <small>
              {task.saving ? (
                t("正在保存…", "Saving…")
              ) : task.changed ? (
                t("有未保存的修改", "Unsaved changes")
              ) : thread ? (
                <>
                  <BookmarkCheck size={12} />
                  {thread.title}
                </>
              ) : (
                workspace.name
              )}
            </small>
          </div>
        </div>
        <div className="pf-tools">
          <button
            className="icon"
            disabled={locks}
            title={t("新对话", "New chat")}
            aria-label={t("新对话", "New chat")}
            onClick={() => void load()}
          >
            <Plus />
          </button>
          <button
            className="icon pf-desktop"
            aria-label={t("收起助手", "Collapse assistant")}
            onClick={collapse}
          >
            <PanelRightClose />
          </button>
          <button
            className="icon pf-phone"
            aria-label={full ? t("底部助手", "Bottom sheet") : t("全屏办理", "Full screen")}
            onClick={() => expand(!full)}
          >
            {full ? <Minimize2 /> : <Maximize2 />}
          </button>
          <button className="icon" aria-label={t("关闭", "Close")} onClick={close}>
            <X />
          </button>
        </div>
      </header>
      <nav className="pf-tabs" aria-label={t("助手功能", "Assistant tools")}>
        {(Object.keys(tabs) as Tab[]).map((name) => (
          <button
            key={name}
            aria-current={tab === name ? "page" : undefined}
            disabled={locks && name !== tab}
            onClick={() => choose(name)}
          >
            {name === "history" && <History size={14} />}
            {t(...tabs[name])}
            {name === "work" && (task.current.draft?.action || task.current.steps?.length) ? (
              <i />
            ) : null}
          </button>
        ))}
      </nav>
      {task.error && (
        <div className="pf-alert" role="alert">
          {task.error}
          {thread && (
            <button className="plain link" disabled={locks} onClick={() => void load(thread.uid, true)}>
              {t("放弃本地改动并重新读取", "Discard local edits and reload")}
            </button>
          )}
          <button className="plain" onClick={() => task.fail("")}>
            <X size={14} />
          </button>
        </div>
      )}
      {tab === "chat" && thread?.state === "done" && (
        <Flag>{t("这项工作已结束。可在办理页重新打开。", "Reopen this work from the Work tab.")}</Flag>
      )}
      {tab === "chat" && summary.length > 0 && (
        <button className="pf-alert" onClick={() => show("work")}>
          {t("引用的业务已改变，核对差异", "Records changed. Review differences")} · {summary.length} →
        </button>
      )}
      <div className="pf-chat" hidden={tab !== "chat"}>
        {children}
      </div>
      {tab !== "chat" && (
        <div className="pf-scroll" ref={body}>
          {tab === "history" ? (
            <HistoryList resume={(uid) => void load(uid)} />
          ) : tab === "work" ? (
            <Work task={task} see={see} />
          ) : target ? (
            <>
              <div className="pf-evidence-nav">
                <button
                  className="plain link"
                  onClick={() => (trail.length ? set(trail.slice(0, -1)) : show("chat"))}
                >
                  {trail.length ? <ArrowLeft size={16} /> : <ChevronLeft size={16} />}
                  {t("返回", "Back")}
                </button>
                <span>
                  {t(...term(target.kind))} · #{target.id}
                </span>
              </div>
              {thread?.references
                .filter((r) => r.kind === target.kind && r.id === target.id)
                .map((record) => (
                  <Compared key={record.id} record={record} />
                ))}
              <Evidence
                key={target.kind + target.id}
                target={target}
                follow={(next) => set([...trail, next])}
                resume={(uid) => void load(uid)}
              />
            </>
          ) : (
            <p className="muted">
              {t(
                "请打开一条业务记录，或在列表中勾选后查看原件、版本和办理记录。",
                "Open a record or select a row to inspect originals, revisions and activity.",
              )}
            </p>
          )}
        </div>
      )}
    </aside>
  )
}
