// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useRef, type FormEvent } from "react"
import { Link, useNavigate } from "react-router-dom"
import {
  ArrowRight,
  ArrowUpRight,
  ArrowUp,
  ChevronRight,
  Inbox,
  Sparkles,
  Mail,
  Route,
  Layers,
  Check,
  RotateCw,
  MessageSquareText,
  Search,
} from "lucide-react"
import { useApp, useLang, useQuery, useDebounced, queryString } from "./api"
import { desk, finance, leads, staff, timestamp } from "./labels"
import { Heading, Load, Empty, Pager, Spinner, Flag } from "./ui"
import { Card } from "./panels"
import type { Page } from "./types"
import {
  briefStates,
  kinds,
  strategies,
  type Signals,
  type BriefRow,
  type Prompt,
  type Strategy,
} from "./decisions"
import { nameOf } from "./movement"
import "./studio.css"

function usePropose() {
  const { api, refresh } = useApp(),
    { lang } = useLang()
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("")
  const guard = useRef(false)
  const navigate = useNavigate()
  async function propose(instruction: Prompt, remote = false, after?: () => void) {
    if (guard.current) return
    guard.current = true
    setBusy(true)
    setError("")
    try {
      const payload = { ...instruction, lang }
      if (remote) {
        const result = await api<{ reading: number }>("studio/read", {
          data: { ...payload, use_model: true },
        })
        payload.reading = result.reading
      }
      const plan = await api<BriefRow>("briefs", { data: payload, key: crypto.randomUUID() })
      refresh()
      after?.()
      navigate("/studio/" + plan.id)
    } catch (error) {
      setError((error as Error).message)
    } finally {
      setBusy(false)
      guard.current = false
    }
  }
  return { propose, busy, error }
}

export function Prepare({
  input,
  after,
  disabled = false,
}: {
  input: Prompt
  after?: () => void
  disabled?: boolean
}) {
  const { workspace } = useApp(),
    { t } = useLang()
  const { propose, busy, error } = usePropose()
  if (!(input.bill ? finance : input.shipment ? staff : desk).includes(workspace.role)) return null
  return (
    <>
      <button
        className="btn ai"
        disabled={busy || disabled}
        onClick={() => propose(input, false, after)}
      >
        {busy ? <Spinner /> : <Sparkles size={15} />}
        {input.bill
          ? t("研判账单", "Review balances")
          : input.shipment
            ? t("规划跟进", "Plan follow-up")
            : t("生成方案", "Plan options")}
      </button>
      {error && <Flag danger>{error}</Flag>}
    </>
  )
}

export function PlanningBox({ compact = false }: { compact?: boolean }) {
  const { workspace, open } = useApp(),
    { t } = useLang()
  const [text, setText] = useState(""),
    [strategy, setStrategy] = useState<Strategy | "">(""),
    [history, setHistory] = useState(true),
    [remote, setRemote] = useState(false)
  const { propose, busy, error } = usePropose()
  const navigate = useNavigate()
  if (!staff.includes(workspace.role)) return null
  const canQuote = desk.includes(workspace.role)
  const placeholder = canQuote
    ? t(
        "粘贴客户委托，或输入单票编号和本次要解决的问题…",
        "Paste shipment instructions or enter a job number and your goal…",
      )
    : t("输入单票编号和需要跟进的问题…", "Enter a shipment number and an issue…")
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!text.trim()) {
      navigate("/studio")
      return
    }
    propose({ text, strategy, use_history: history }, remote)
  }
  return (
    <form className={"plan-box" + (compact ? " compact" : "")} onSubmit={submit}>
      {compact ? (
        <div className="plan-mini">
          <button type="button" className="plan-mark" onClick={() => navigate("/studio")}>
            <Sparkles size={17} /> {t("智能作业", "Plan work")}
          </button>
          <input
            name="instruction"
            autoComplete="off"
            maxLength={12000}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={placeholder}
            aria-label={t("业务目标", "Goal")}
          />
          <button className="btn ai" disabled={busy}>
            {busy ? <Spinner /> : text.trim() ? t("生成方案", "Plan") : t("进入作业台", "Workbench")}
            <ArrowRight size={16} />
          </button>
        </div>
      ) : (
        <>
          <div className="plan-title">
            <div className="plan-mark">
              <Sparkles size={19} />
              {t("需要处理什么？", "What needs attention?")}
            </div>
            <span>{remote ? workspace.model : t("本地处理", "Local processing")}</span>
          </div>
          <textarea
            name="instruction"
            required
            autoFocus={false}
            rows={4}
            aria-label={t("业务目标", "Goal")}
            value={text}
            maxLength={12000}
            onChange={(e) => setText(e.target.value)}
            placeholder={placeholder}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) e.currentTarget.form?.requestSubmit()
            }}
          />
          <div className="plan-controls">
            {canQuote && (
              <>
                <button type="button" className="plain link" onClick={() => open({ kind: "inbox" })}>
                  <Inbox size={15} />
                  {t("导入来件", "Import email")}
                </button>
                <select
                  title={t("方案偏好", "Preference")}
                  value={strategy}
                  onChange={(e) => setStrategy(e.target.value as Strategy | "")}
                >
                  <option value="">{t("识别业务目标", "Infer objective")}</option>
                  {Object.keys(strategies).map((s) => (
                    <option key={s} value={s}>
                      {nameOf(t, strategies, s)}
                    </option>
                  ))}
                </select>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={history}
                    onChange={(e) => setHistory(e.target.checked)}
                  />
                  {t("参考客户历史", "Use customer history")}
                </label>
                {workspace.ai && workspace.provider && (
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={remote}
                      onChange={(e) => setRemote(e.target.checked)}
                    />
                    {t("允许本次模型解析", "Use AI provider once")}
                  </label>
                )}
              </>
            )}
            <button className="btn primary" disabled={busy || !text.trim()}>
              {busy ? <Spinner /> : <ArrowUp size={16} />} {t("生成方案", "Prepare plan")}
            </button>
          </div>
          {remote && (
            <Flag>
              {t(
                "仅发送本次输入或指定来件的主题和正文至已配置的模型服务。请先确认可共享这些资料。",
                "Only this text or the selected mail subject and body goes to the configured provider. Check permission before proceeding.",
              )}
            </Flag>
          )}
        </>
      )}
      {!!error && <Flag danger>{error}</Flag>}
    </form>
  )
}

export function BriefBadge({ row }: { row: BriefRow }) {
  const { t } = useLang()
  return <span className={"plan-state " + row.state}>{nameOf(t, briefStates, row.state)}</span>
}

function Worklist({ signals }: { signals: Signals }) {
  const { t } = useLang()
  const { propose, busy, error } = usePropose()
  const navigate = useNavigate()
  const { workspace } = useApp()
  const canSearch = staff.includes(workspace.role)
  const [mode, setMode] = useState("")
  const [input, setInput] = useState("")
  const [history, setHistory] = useState<string[]>([])
  const q = useDebounced(input.trim())
  const finding = Boolean(mode || input.trim())
  const result = useQuery<Pick<Signals, "queue"> & { next: string }>(
    finding && q === input.trim()
      ? "studio/backlog?" + queryString({ q, mine: mode === "mine" ? "1" : "", after: history.at(-1) })
      : null,
  )
  const queue = finding ? result.data?.queue || [] : signals.queue
  const next = result.data?.next
  return (
    <Card
      title={
        <>
          <Layers size={18} />
          {t("等待处理的业务", "Work needing attention")}
        </>
      }
      actions={
        <Link className="link" to="/decisions">
          {t("查看待处理", "Action center")}
          <ChevronRight size={14} />
        </Link>
      }
      flush
    >
      {canSearch && (
        <div className="plan-search queue-search">
          <Search size={15} />
          <input
            type="search"
            maxLength={150}
            aria-label={t("搜索业务待办", "Search operations")}
            placeholder={t("任务、单号", "Task or reference")}
            value={input}
            onChange={(e) => {
              setInput(e.target.value)
              if (e.target.value.trim() && !mode) setMode("all")
              setHistory([])
            }}
          />
          <select
            aria-label={t("待办范围", "Queue scope")}
            value={mode}
            onChange={(e) => {
              setMode(e.target.value)
              if (!e.target.value) setInput("")
              setHistory([])
            }}
          >
            <option value="">{t("优先事项", "Highlights")}</option>
            <option value="all">{t("全部待办", "All tasks")}</option>
            <option value="mine">{t("我负责的", "Mine")}</option>
          </select>
        </div>
      )}
      {finding && !result.data ? (
        <Load {...result} />
      ) : queue.length ? (
        <div className="plan-queue" key={history.length}>
          {queue.map((s) => (
            <button
              className="plan-signal"
              key={s.type + s.id + s.kind}
              onClick={() => (s.link ? navigate(s.link) : propose({ [s.type]: s.id }))}
              disabled={busy}
            >
              <span className={"signal-icon " + s.kind}>
                {s.kind === "mail" ? <Mail size={17} /> : <Route size={17} />}
              </span>
              <span>
                <strong>{s.label}</strong>
                <small>
                  {s.mine && t("我的 · ", "Mine · ")}
                  {s.number} · {nameOf(t, kinds, s.kind)} {s.due || ""}
                </small>
              </span>
              <ArrowUpRight size={16} />
            </button>
          ))}
        </div>
      ) : (
        <Empty>
          {finding
            ? t("未找到符合条件的待办。", "No matching tasks.")
            : t(
                "有新委托或运输异常时，可在这里生成处理方案。",
                "New enquiries and exceptions appear here.",
              )}
        </Empty>
      )}
      {finding && (history.length > 0 || next) && (
        <div className="queue-pages">
          <button
            className="plain link"
            disabled={!history.length}
            onClick={() => setHistory(history.slice(0, -1))}
          >
            {t("上一页", "Previous")}
          </button>
          <small>{history.length + 1}</small>
          <button
            className="plain link"
            disabled={!next}
            onClick={() => next && setHistory([...history, next])}
          >
            {t("下一页", "Next")}
          </button>
        </div>
      )}
      {!!error && (
        <div className="studio-pad">
          <Flag danger>{error}</Flag>
        </div>
      )}
    </Card>
  )
}

function History() {
  const { t } = useLang()
  const [filter, setFilter] = useState(""),
    [query, setQuery] = useState("")
  const [page, setPage] = useState(1)
  const q = useDebounced(query)
  const list = useQuery<Page<BriefRow>>("briefs?" + queryString({ state: filter, q, page, limit: 10 }))
  return (
    <Card
      flush
      title={
        <>
          <MessageSquareText size={18} />
          {t("方案记录", "Plans")}
        </>
      }
      actions={
        <select
          className="short"
          aria-label={t("方案状态", "Plan status")}
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value)
            setPage(1)
          }}
        >
          <option value="">{t("全部状态", "All states")}</option>
          {Object.keys(briefStates).map((k) => (
            <option value={k} key={k}>
              {nameOf(t, briefStates, k)}
            </option>
          ))}
        </select>
      }
    >
      <div className="plan-search">
        <Search size={15} />
        <input
          value={query}
          placeholder={t("搜索方案、客户或关联单号", "Search plans or references")}
          onChange={(e) => {
            setQuery(e.target.value)
            setPage(1)
          }}
        />
      </div>
      {!list.data ? (
        <Load {...list} />
      ) : list.data.count ? (
        <>
          <div className="plan-records">
            {list.data.results.map((row) => (
              <Link to={"/studio/" + row.id} key={row.id}>
                <div>
                  <strong>{row.title}</strong>
                  <small>
                    {row.number} · {row.author} · {timestamp(row.created_at)}
                    {row.quote_number
                      ? " · " + row.quote_number
                      : row.task_number
                        ? " · " + row.task_number
                        : ""}
                  </small>
                </div>
                <BriefBadge row={row} />
                <ChevronRight size={16} />
              </Link>
            ))}
          </div>
          <Pager page={page} total={list.data.count} limit={10} onPage={setPage} />
        </>
      ) : (
        <Empty>{t("当前没有方案记录。", "No plans yet.")}</Empty>
      )}
    </Card>
  )
}

export default function Studio() {
  const info = useQuery<Signals>("studio")
  const { workspace } = useApp()
  const { t } = useLang()
  return (
    <>
      <Heading
        title={t("智能作业台", "AI workbench")}
        subtitle={t(
          "从委托与异常生成可复查的行动，确认后写入业务。",
          "Review actions grounded in enquiries and exceptions before applying them.",
        )}
        actions={
          <>
            {(leads.includes(workspace.role) || workspace.role === "auditor") && (
              <Link className="btn" to="/analytics?report=advice">
                {t("建议成效分析", "Decision outcomes")} <ArrowUpRight size={15} />
              </Link>
            )}
            <button className="btn" onClick={() => info.retry()}>
              <RotateCw size={14} />
              {t("刷新", "Refresh")}
            </button>
          </>
        }
      />
      <div className="workbench">
        <div className="stack">
          <PlanningBox />
          {info.data && (
            <div className="studio-stats">
              {[
                ["pending", t("待确认", "Pending")],
                ["done", t("已执行", "Applied")],
                ["won", t("报价成交", "Won")],
                ["completed", t("跟进完结", "Resolved")],
              ].map(([s, name]) => (
                <div key={s}>
                  <small>{name}</small>
                  <strong>{info.data!.activity[s]}</strong>
                </div>
              ))}
            </div>
          )}
          <History />
        </div>
        <div className="stack">
          {info.data ? (
            <>
              <Worklist signals={info.data} />
              <Card
                title={
                  <>
                    <Check size={17} />
                    {t("处理反馈", "Feedback")}
                  </>
                }
              >
                <div className="plan-feedback">
                  {[
                    ["useful", t("有效", "Useful")],
                    ["changed", t("待改进", "Needs work")],
                    ["revised", t("修订", "Revised")],
                    ["declined", t("未采纳", "Declined")],
                    ["withdrawn", t("已撤回", "Withdrawn")],
                  ].map(([code, title]) => (
                    <span key={code}>
                      {title}
                      <strong>{info.data!.activity[code]}</strong>
                    </span>
                  ))}
                </div>
              </Card>
            </>
          ) : (
            <Load {...info} />
          )}
        </div>
      </div>
    </>
  )
}
