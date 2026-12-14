// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useMemo, useRef, useState } from "react"
import { Link } from "react-router-dom"
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronDown,
  CircleCheck,
  ClipboardCheck,
  LoaderCircle,
  UserRound,
} from "lucide-react"
import { ApiError, useApp, useLang } from "../api"
import { Confidence } from "../confidence"
import { stageName } from "../movement"
import { timestamp } from "../labels"
import type { Performance, ReportOrigin } from "../decisions"
import { Flag, Modal, Pager, useSubmit } from "../ui"
import { interval, selectedCaption, text, useTitles, type Result } from "./data"
import { basis, signals } from "./followup-source"
import "./followups.css"

type Target = { id: number; number: string }
type Job = Pick<ReportOrigin, "flags" | "reference" | "age"> & {
  shipment: number
  number: string
  customer: string
  master: string
  house: string
  mode: string
  direction: string
  carrier: string
  origin: string
  destination: string
  stage: string
  owner: string
  fallback: boolean
  date: string
  state: "ready" | "assigned" | "review" | "ended"
  previous: (Target & { completed: string }) | null
  action: {
    code: string
    key: string
    title: [string, string]
    priority: string
    notes: string
    due_on: string
  } | null
  task: (Target & { title: string; due_on: string; managed: boolean }) | null
  performance: Performance | null
}
type Review = Pick<ReportOrigin, "labels" | "count" | "page" | "time_zone" | "today" | "selected"> & {
  rows: Job[]
  ticket: string
  pages: number
  page_size: number
  actionable: number
  flags: Record<string, number>
}
type Receipt = {
  created: {
    shipment: number
    number: string
    task: number
    task_number: string
    plan: number
    reference: string
    owner: string
    due_on: string
  }[]
}

function Card({
  job: j,
  checked,
  toggle,
  disabled,
}: {
  job: Job
  checked: boolean
  toggle: () => void
  disabled: boolean
}) {
  const { t } = useLang(),
    title = useTitles()
  const { action, task } = j
  const state = {
    ready: t("可交办", "Ready"),
    assigned: t("已有任务", "Assigned"),
    review: t("人工核实", "Review"),
    ended: t("已结束", "Ended"),
  }
  const names = signals(t)
  const info = basis(t, j)
  return (
    <article className={"fr-job " + j.state + (checked ? " checked" : "")} aria-label={j.number}>
      <div className="fr-main">
        {action ? (
          <input
            type="checkbox"
            disabled={disabled}
            aria-label={t("选择 ", "Select ") + j.number}
            checked={checked}
            onChange={toggle}
          />
        ) : (
          <span className="fr-mark" aria-hidden>
            {j.state === "assigned" ? <ClipboardCheck size={17} /> : null}
          </span>
        )}
        <div className="fr-head">
          <Link to={"/shipments/" + j.shipment} className="link" target="_blank" rel="noopener">
            {j.number}
            <ArrowUpRight size={13} />
          </Link>
          <span>{j.customer}</span>
        </div>
        <span className="fr-state">{state[j.state]}</span>
      </div>
      <div className="fr-grid">
        <div>
          <b className="fr-route">
            {j.origin}
            <ArrowRight size={13} />
            {j.destination}
          </b>
          <span>
            {[
              title("mode", j.mode),
              title("direction", j.direction),
              stageName(t, j.stage, j) || title("stage", j.stage),
            ].join(" · ")}
          </span>
          <small>{[j.carrier, j.master, j.house].filter(Boolean).join(" · ")}</small>
        </div>
        <div>
          <strong>{j.flags.map((f) => names[f]).join(" / ")}</strong>
          {info && <span>{info}</span>}
          <small>
            {t("统计归属日", "Report date")} {j.date}
          </small>
          {j.performance && <Confidence value={j.performance} job />}
        </div>
        <div>
          {action ? (
            <b>{t(...action.title)}</b>
          ) : task ? (
            <Link to={"/tasks/" + task.id} className="link" target="_blank" rel="noopener">
              {task.number} · {task.title}
              <ArrowUpRight size={13} />
            </Link>
          ) : (
            <span>
              {j.state === "ended"
                ? t("按历史事实保留，不再交办。", "Retained as history. No assignment.")
                : t("当前环节需打开单票核对。", "Open the job to check the current step.")}
            </span>
          )}
          {(action || task) && (
            <span className="fr-owner">
              <UserRound size={13} />
              {j.owner || t("未指派", "Unassigned")}
              {j.fallback && t("（当前经办）", " (you)")} · {t("到期", "Due")}{" "}
              {action?.due_on || task?.due_on}
            </span>
          )}
          {action && (
            <details className="fr-detail">
              <summary>
                <ChevronDown size={13} />
                {t("核对任务内容", "Check task notes")}
              </summary>
              <p>{action.notes}</p>
            </details>
          )}
          {j.previous && (
            <small>
              {t("上次跟进已办，凭据仍待补充。", "Prior follow-up completed. Evidence still pending.")}{" "}
              <Link className="link" to={"/tasks/" + j.previous.id} target="_blank" rel="noopener">
                {j.previous.number} · {timestamp(j.previous.completed)}
              </Link>
            </small>
          )}
        </div>
      </div>
    </article>
  )
}

function Done({ value, close }: { value: Receipt; close: () => void }) {
  const { t } = useLang()
  const frame = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    frame.current?.focus()
  }, [])
  return (
    <>
      <div className="modal-body">
        <h3 tabIndex={-1} ref={frame} className="fr-done" role="status">
          <CircleCheck size={20} />
          {t(`已交办 ${value.created.length} 票`, `Assigned ${value.created.length} jobs`)}
        </h3>
        <p>
          {t(
            "核对说明已记入方案。打开方案可按最新单票凭据复查问题是否解决。",
            "Each decision records the review note. Check the proposal against current job evidence to see if the issue has cleared.",
          )}
        </p>
        <div className="fr-receipts">
          {value.created.map((x) => (
            <div key={x.plan}>
              <div>
                <Link to={"/shipments/" + x.shipment} className="link">
                  {x.number}
                </Link>
                <small>
                  {x.owner} · {t("到期", "Due")} {x.due_on}
                </small>
              </div>
              <div className="actions">
                <Link className="link" to={"/tasks/" + x.task}>
                  {t("任务 ", "Task ") + x.task_number}
                </Link>
                <Link className="btn tiny" to={"/studio/" + x.plan}>
                  {t("方案 ", "Proposal ") + x.reference}
                  <ArrowUpRight size={14} />
                </Link>
              </div>
            </div>
          ))}
        </div>
      </div>
      <footer className="form-footer">
        <div className="actions">
          <button className="btn primary" type="button" onClick={close}>
            {t("返回报表", "Back to report")}
          </button>
        </div>
      </footer>
    </>
  )
}
export default function Followups({ report: r, close }: { report: Result; close: () => void }) {
  const { t, lang } = useLang(),
    { api, refresh } = useApp(),
    title = useTitles()
  const [page, move] = useState(1),
    [pass, retry] = useState(0)
  const [base] = useState(() => ({ scope: { ...r.scope, ...r.selection }, digest: r.digest, lang }))
  const input = useMemo(() => ({ ...base, page }), [base, page])
  const [read, setRead] = useState<{ data?: Review; failure?: string; outdated?: boolean }>({})
  const [receipt, finish] = useState<Receipt>()
  const [picked, pick] = useState<number[]>([])
  const [note, write] = useState(""),
    [checked, verify] = useState(false),
    [expired, invalidate] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const view = read.data
  const chosen = view?.rows.filter((j) => j.action && picked.includes(j.shipment)) || []
  const { run, busy, error } = useSubmit(async (_, key) => {
    if (!view || !chosen.length || !note.trim() || !checked || expired) return
    try {
      const result = await api<Receipt>("performance/followups/confirm", {
        data: {
          ...input,
          ticket: view.ticket,
          items: chosen.map((j) => ({ shipment: j.shipment, choice: j.action!.key })),
          reason: note.trim(),
          checked,
        },
        key,
      })
      finish(result)
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) invalidate(true)
      throw e
    }
  })
  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    api<Review>("performance/followups", { data: input, signal })
      .then((data) => {
        if (!signal.aborted) setRead({ data })
      })
      .catch((e) => {
        if (!signal.aborted)
          setRead({ failure: e.message, outdated: e instanceof ApiError && e.status === 409 })
      })
    return () => controller.abort()
  }, [api, input, pass])
  function reload(n: number) {
    root.current?.closest("dialog")?.scrollTo({ top: 0 })
    verify(false)
    pick([])
    setRead({})
    move(n)
    retry((p) => p + 1)
  }
  function renew() {
    close()
    refresh()
  }
  function update(ids: number[]) {
    pick(ids)
    verify(false)
  }
  const label = selectedCaption(r, title, t)
  const locked = expired || busy
  const ready = view?.rows.filter((x) => x.action) || []
  const assigned = view?.rows.filter((x) => x.state === "assigned").length || 0
  const names = signals(t)
  return (
    <Modal
      size="service-review"
      title={t("逐票跟进", "Job follow-ups")}
      locked={busy}
      close={receipt || expired ? renew : close}
    >
      {receipt ? (
        <Done value={receipt} close={renew} />
      ) : (
        <form onSubmit={run}>
          <div ref={root} className="modal-body">
            {read.failure ? (
              <Flag danger>
                {read.failure}{" "}
                <button
                  type="button"
                  className="link"
                  onClick={read.outdated ? renew : () => reload(page)}
                >
                  {read.outdated ? t("刷新报表", "Refresh report") : t("重试", "Retry")}
                </button>
              </Flag>
            ) : !view ? (
              <div className="fr-load" role="status">
                <LoaderCircle size={18} className="spin" />
                {t("正在核对单票、凭据和已有任务…", "Checking jobs, evidence and existing tasks…")}
              </div>
            ) : (
              <>
                <div className="fr-intro">
                  <div>
                    <b>
                      {text(t, view.labels.report)} · {text(t, view.labels.metric)}
                    </b>
                    <span>
                      {[text(t, view.labels.day), interval(r.scope.from_on, r.scope.through), label]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                    <small>
                      {view.today} · {view.time_zone}
                    </small>
                  </div>
                  <div className="fr-stat">
                    <strong>{view.count}</strong> / {view.selected}{" "}
                    <span>{t("需核实 / 已选明细", "Flagged / selected")}</span>
                  </div>
                </div>
                <div className="fr-flags">
                  {Object.entries(view.flags).map(([key, n]) => (
                    <span key={key}>
                      {names[key]} <b>{n}</b>
                    </span>
                  ))}
                </div>
                <p className="fr-hint">
                  {r.report.key === "service"
                    ? t(
                        "按最早待核实节点距今的天数排序。缺凭据时先核实前置环节，实际延误以回执为准。",
                        "Ordered by days since the earliest missing milestone. Check earlier steps first. Only actual evidence establishes a delay.",
                      )
                    : t(
                        "同一票只交办一次，缺少的件数、毛重和体积合并核实。",
                        "One assignment per job covers all missing pieces, weight and volume.",
                      )}
                </p>
                <div className="fr-pick">
                  <b>
                    {t(
                      `本页可交办 ${view.actionable} · 已有任务 ${assigned}`,
                      `This page · ${view.actionable} ready · ${assigned} assigned`,
                    )}
                  </b>
                  {ready.length > 0 && (
                    <button
                      type="button"
                      className="link"
                      disabled={locked}
                      onClick={() =>
                        update(chosen.length === ready.length ? [] : ready.map((j) => j.shipment))
                      }
                    >
                      {chosen.length === ready.length
                        ? t("取消全选", "Clear selection")
                        : t("选择本页可交办项", "Select ready jobs on this page")}
                    </button>
                  )}
                </div>
                <div className="fr-jobs">
                  {view.rows.map((j) => (
                    <Card
                      key={j.shipment}
                      job={j}
                      disabled={locked}
                      checked={picked.includes(j.shipment)}
                      toggle={() =>
                        update(
                          picked.includes(j.shipment)
                            ? picked.filter((id) => id !== j.shipment)
                            : [...picked, j.shipment],
                        )
                      }
                    />
                  ))}
                </div>
                {view.pages > 1 &&
                  (picked.length || locked ? (
                    <p className="fr-hint">
                      {t(
                        "已选项仅在本页有效。请先交办或取消选择再翻页。",
                        "Assignments are per page. Confirm or clear the selection before changing pages.",
                      )}
                    </p>
                  ) : (
                    <Pager
                      page={view.page}
                      total={view.count}
                      limit={view.page_size}
                      onPage={(n) => {
                        write("")
                        reload(n)
                      }}
                    />
                  ))}
                {!!ready.length && (
                  <fieldset className="fr-approval" disabled={locked}>
                    <label>
                      <b>{t("核对说明", "Review note")}</b>
                      <textarea
                        name="reason"
                        rows={2}
                        autoComplete="off"
                        maxLength={400}
                        required
                        value={note}
                        onChange={(e) => {
                          write(e.target.value)
                          verify(false)
                        }}
                        placeholder={t(
                          "填写已核对的事实与交办原因，记入每份方案",
                          "Record what you checked and why you are assigning these jobs",
                        )}
                      />
                    </label>
                    <label className="fr-consent">
                      <input
                        name="checked"
                        type="checkbox"
                        checked={checked}
                        disabled={!picked.length}
                        onChange={(e) => verify(e.target.checked)}
                        required
                      />
                      {t(
                        "我已核实所选单票、负责人和到期日，仅创建内部任务。",
                        "I checked the selected jobs, owners and due dates. Create internal tasks only.",
                      )}
                    </label>
                  </fieldset>
                )}
              </>
            )}
          </div>
          {view && (
            <footer className="form-footer">
              {error && (
                <Flag danger>
                  {error}{" "}
                  {expired && (
                    <button type="button" className="link" onClick={renew}>
                      {t("刷新报表", "Refresh report")}
                    </button>
                  )}
                </Flag>
              )}
              <div className="fr-confirm">
                <span aria-live="polite">
                  {view.pages > 1 &&
                    t(`第 ${page}/${view.pages} 页 · `, `Page ${page}/${view.pages} · `)}
                  {t(`已选 ${chosen.length} 票`, `${chosen.length} selected`)}
                </span>
                <div className="actions">
                  <button
                    type="button"
                    disabled={busy}
                    className="btn"
                    onClick={expired ? renew : close}
                  >
                    {t("返回报表", "Back to report")}
                  </button>
                  {ready.length > 0 && (
                    <button
                      className="btn primary"
                      type="submit"
                      disabled={locked || !chosen.length || !checked || !note.trim()}
                    >
                      {busy ? <LoaderCircle size={16} className="spin" /> : <Check size={16} />}
                      {t("确认交办", "Confirm tasks")}
                    </button>
                  )}
                </div>
              </div>
            </footer>
          )}
        </form>
      )}
    </Modal>
  )
}
