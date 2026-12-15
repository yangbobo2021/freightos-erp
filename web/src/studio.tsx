// SPDX-FileCopyrightText: 2026 yangbobo2021
import { providerTitle } from "./companion/model"
import { lazy, Suspense, useState, useRef, useLayoutEffect, type FormEvent } from "react"
import { Link, useNavigate } from "react-router-dom"
import {
  ArrowRight,
  ArrowUpRight,
  ArrowUp,
  ChevronRight,
  Inbox,
  Paperclip,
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
import { commercial, desk, finance, leads, staff, timestamp } from "./labels"
import { Heading, Load, Empty, Pager, Spinner, Flag } from "./ui"
import { Card } from "./panels"
import type { Page } from "./types"
import {
  briefStates,
  kinds,
  strategies,
  planLink,
  type Signals,
  type BriefRow,
  type Prompt,
  type Strategy,
} from "./decisions"
import { nameOf } from "./movement"
import { suggest, type GoalMode } from "./questions/goal"
import { isChange, noticeAccess } from "./carrier/detect"
import NewNotice from "./carrier/new"
import { isPayerLetter } from "./receipts/detect"
import "./studio.css"

const NewPayment = lazy(() => import("./receipts/mail"))
const Triage = lazy(() => import("./triage"))

function usePropose() {
  const { api, refresh } = useApp(),
    { lang } = useLang()
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [failedSource, setFailed] = useState("")
  const guard = useRef(false)
  const navigate = useNavigate()
  async function propose(instruction: Prompt, remote = false, after?: () => void, focus?: string) {
    if (guard.current) return
    guard.current = true
    setBusy(true)
    setError("")
    setFailed("")
    let sending = remote
    try {
      const payload = { ...instruction, lang }
      if (remote) {
        const result = await api<{ reading: number }>("studio/read", {
          data: { ...payload, use_model: true },
        })
        sending = false
        payload.reading = result.reading
      }
      const plan = await api<BriefRow>("briefs", { data: payload, key: crypto.randomUUID() })
      refresh()
      after?.()
      navigate(planLink("/studio/" + plan.id, focus))
    } catch (error) {
      setError((error as Error).message)
      if (sending) setFailed(instruction.text || "")
    } finally {
      setBusy(false)
      guard.current = false
    }
  }
  return { propose, busy, error, failedSource }
}

export function Prepare({
  input,
  after,
  focus,
  disabled = false,
}: {
  input: Prompt
  focus?: string
  after?: () => void
  disabled?: boolean
}) {
  const { workspace } = useApp(),
    { t } = useLang()
  const { propose, busy, error } = usePropose()
  if (input.profit_currency && !commercial.includes(workspace.role)) return null
  if (!(input.bill ? finance : input.shipment ? staff : desk).includes(workspace.role)) return null
  return (
    <>
      <button
        className="btn ai"
        disabled={busy || disabled}
        onClick={() => propose(input, false, after, focus)}
      >
        {busy ? <Spinner /> : <Sparkles size={15} />}
        {input.profit_currency
          ? t("研判毛利差异", "Review margin")
          : input.bill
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
  const { workspace, open, ask, notice } = useApp(),
    { t } = useLang()
  const [text, setText] = useState(""),
    [strategy, setStrategy] = useState<Strategy | "">(""),
    [history, setHistory] = useState(true),
    [remote, setRemote] = useState(false),
    [action, setAction] = useState<GoalMode | "carrier" | "remit">("auto"),
    [intake, setIntake] = useState(false),
    [inbound, setInbound] = useState<boolean | File>(false),
    [payment, setPayment] = useState(false)
  const input = useRef<HTMLTextAreaElement>(null)
  const { propose, busy, error, failedSource } = usePropose()
  const navigate = useNavigate()
  useLayoutEffect(() => {
    if (compact && input.current) {
      input.current.style.height = "0px"
      input.current.style.height = Math.min(160, input.current.scrollHeight) + "px"
    }
  }, [text, compact, action])
  if (!staff.includes(workspace.role)) return null
  const deskWork = desk.includes(workspace.role)
  const placeholder = deskWork
    ? t(
        "粘贴多行委托、查件，或询问账单和经营指标…",
        "Paste an enquiry, track freight, check a bill or ask about performance…",
      )
    : finance.includes(workspace.role)
      ? t(
          "输入账单号、单票号，或询问经营指标…",
          "Enter a bill or shipment number or ask about performance…",
        )
      : t("输入单票编号跟进，或查询运输进度…", "Enter a shipment number to follow up or track freight…")
  const value = text.trim()
  const predicted = suggest(value, "auto", deskWork)
  const payerText = isPayerLetter(value)
  const canPay = finance.includes(workspace.role)
  const canReceive = deskWork || canPay || noticeAccess(workspace.role)
  const automatic = payerText
    ? canPay
      ? "remit"
      : "finance"
    : !["job", "inbox", "finance", "service"].includes(predicted) &&
        isChange(value.normalize("NFKC"), workspace.role)
      ? "carrier"
      : predicted
  const route =
    action === "auto"
      ? automatic
      : action === "carrier" || action === "remit"
        ? action
        : suggest(value, action, deskWork)
  const carrier = route === "carrier" && noticeAccess(workspace.role)
  const remit = canPay && route === "remit"
  const question =
    route === "answer" || route === "service" || route === "finance" || route === "freight"
  const quote = route === "quote" || route === "inbox"
  const provider = !!value && !compact && quote && remote && !payerText
  const size = Array.from(value).length
  const limit = carrier || remit ? 60000 : question ? 1500 : 12000
  const exceeds = size > limit
  const label = {
    answer: t("查询业务", "Business query"),
    freight: t("查询运输", "Freight query"),
    finance: t("核对账单", "Check bill"),
    service: t("核对工单与补件", "Check service and files"),
    quote: t("委托方案", "Enquiry plan"),
    job: t("单票跟进", "Job follow-up"),
    inbox: t("来件方案", "Inbox plan"),
    carrier: t("承运改期或回执", "Carrier change or receipt"),
    remit: t("核对付款来件", "Review payment advice"),
  }[automatic]
  const send = remit
    ? t("核对报付", "Review payment")
    : carrier
      ? t("核对通知", "Review notice")
      : question
        ? t("查询", "Ask")
        : compact
          ? t("生成方案", "Plan")
          : t("生成方案", "Prepare plan")
  function submit(event: FormEvent) {
    event.preventDefault()
    if (busy || exceeds) return
    if (!value) {
      if (compact) navigate("/studio")
      return
    }
    if (remit) {
      setPayment(true)
      return
    }
    if (carrier) {
      setIntake(true)
      return
    }
    if (question) {
      ask({ question: value, runLocally: true })
      return
    }
    void propose(
      {
        text,
        ...(quote ? { strategy, use_history: history } : {}),
        ...(action === "mail" ? { as_enquiry: true } : {}),
      },
      provider,
    )
    setRemote(false)
  }
  const field = (
    <textarea
      name="instruction"
      ref={input}
      rows={compact ? 1 : 4}
      placeholder={placeholder}
      aria-label={t("业务目标", "Goal")}
      required={!compact}
      disabled={busy}
      autoComplete="off"
      value={text}
      aria-invalid={exceeds}
      onChange={(e) => {
        setText(e.target.value)
        setRemote(false)
        if (
          !e.target.value ||
          (action === "work" &&
            ["finance", "service"].includes(suggest(e.target.value, "auto", deskWork)))
        )
          setAction("auto")
      }}
      onKeyDown={(e) => {
        if (
          e.key === "Enter" &&
          !e.nativeEvent.isComposing &&
          (e.metaKey || e.ctrlKey || (compact && !e.shiftKey && !text.includes("\n")))
        ) {
          e.preventDefault()
          e.currentTarget.form?.requestSubmit()
        }
      }}
    />
  )
  const picker = !!value && (
    <select
      className="goal-kind"
      aria-label={t("处理方式", "How to handle")}
      value={action}
      disabled={busy}
      onChange={(e) => {
        setRemote(false)
        setAction(e.target.value as GoalMode | "carrier" | "remit")
      }}
    >
      <option value="auto">
        {t("自动", "Auto")} · {label}
      </option>
      {noticeAccess(workspace.role) && (
        <option value="carrier">{t("核对承运改期或回执", "Review a carrier change or receipt")}</option>
      )}
      {canPay && <option value="remit">{t("核对付款来件", "Review payment advice")}</option>}
      <option value="query">{t("仅查询业务", "Query only")}</option>
      {!["finance", "service", "remit"].includes(automatic) && (
        <option value="work">
          {deskWork
            ? t("按业务编号或委托规划", "Plan from a reference or enquiry")
            : t("规划单票跟进", "Plan job follow-up")}
        </option>
      )}
      {deskWork && <option value="mail">{t("按委托原文处理", "Treat as enquiry text")}</option>}
    </select>
  )
  const submitButton = (
    <button
      className={"btn " + (compact ? "ai" : "primary")}
      disabled={busy || exceeds || (!compact && !value)}
    >
      {busy ? (
        <Spinner />
      ) : compact ? (
        <>
          {value ? send : t("进入作业台", "Workbench")}
          <ArrowRight size={16} />
        </>
      ) : (
        <>
          <ArrowUp size={16} />
          {send}
        </>
      )}
    </button>
  )
  return (
    <>
      {inbound && (
        <Suspense fallback={<Spinner />}>
          <Triage
            initial={typeof inbound === "boolean" ? text : ""}
            dropped={typeof inbound === "boolean" ? undefined : inbound}
            close={() => setInbound(false)}
            batch={
              deskWork
                ? () => {
                    setInbound(false)
                    open({ kind: "inbox", enquiryFiles: true })
                  }
                : undefined
            }
          />
        </Suspense>
      )}
      {payment && canPay && (
        <Suspense fallback={<Spinner />}>
          <NewPayment initial={text} close={() => setPayment(false)} />
        </Suspense>
      )}
      {intake && noticeAccess(workspace.role) && (
        <NewNotice initial={text} close={() => setIntake(false)} />
      )}
      <form
        className={"plan-box" + (compact ? " compact" : "")}
        onSubmit={submit}
        onDragOver={(e) => {
          if (canReceive && e.dataTransfer.types.includes("Files")) e.preventDefault()
        }}
        onDrop={(e) => {
          if (!canReceive || !e.dataTransfer.files.length) return
          e.preventDefault()
          if (busy) return
          const files = e.dataTransfer.files
          if (files.length !== 1 || !files[0].size || files[0].size > 8 * 1024 * 1024) {
            notice(
              t(
                "请拖入一份非空原件，最大 8 MB。多份委托资料可从导入来件中添加。",
                "Drop one non-empty file up to 8 MB. Choose Import email to add multiple enquiry files.",
              ),
              true,
            )
            return
          }
          setInbound(files[0])
        }}
      >
        {compact ? (
          <div className="plan-mini">
            <button type="button" className="plan-mark" onClick={() => navigate("/studio")}>
              <Sparkles size={17} /> {t("智能作业", "Plan work")}
            </button>
            {field}
            {picker}
            <div className="plan-shortcuts">
              {canReceive && (
                <button
                  disabled={busy}
                  type="button"
                  className="plan-clip"
                  title={t("导入来件", "Import email")}
                  aria-label={t("导入来件", "Import email")}
                  onClick={() => setInbound(true)}
                >
                  <Paperclip size={17} />
                </button>
              )}
              {submitButton}
            </div>
          </div>
        ) : (
          <>
            <div className="plan-title">
              <div className="plan-mark">
                <Sparkles size={19} />
                {t("需要处理什么？", "What needs attention?")}
              </div>
              <span>{provider ? workspace.model : t("本地处理", "Local processing")}</span>
            </div>
            {field}
            <div className="plan-controls">
              {picker}
              {noticeAccess(workspace.role) && !value && (
                <Link className="plain link" to="/carrier-notices">
                  <Route size={15} />
                  {t("承运通知", "Carrier notices")}
                </Link>
              )}
              {canReceive && (
                <button
                  type="button"
                  className="plain link"
                  disabled={busy}
                  onClick={() => setInbound(true)}
                >
                  <Inbox size={15} />
                  {t("导入来件", "Import email")}
                </button>
              )}
              {deskWork && (
                <>
                  {quote && (
                    <>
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
                      {workspace.ai && workspace.provider && !payerText && (
                        <label className="check">
                          <input
                            type="checkbox"
                            checked={remote}
                            disabled={!value}
                            onChange={(e) => setRemote(e.target.checked)}
                          />
                          {t("允许本次模型解析", "Use AI provider once")}
                        </label>
                      )}
                    </>
                  )}
                </>
              )}
              {submitButton}
            </div>
          </>
        )}
        {exceeds ? (
          <Flag danger>
            {t(
              `已输入 ${size} 字。本次最多 ${limit} 字，未截断或提交。`,
              `${size} characters entered. Maximum ${limit}. Nothing was truncated or submitted.`,
            )}
          </Flag>
        ) : (
          !!value && (
            <div className="goal-hint" role="status">
              {remit
                ? t(
                    "在本机构按账单分配核对客户报付。核实银行依据后才登记到账。",
                    "Review payment allocations locally. Only bank verification can post a receipt.",
                  )
                : carrier
                  ? t(
                      "在本机构核对改期原文、班次和受影响的单票，不向外发送。",
                      "Check the original, service and affected shipments locally. Nothing will be sent externally.",
                    )
                  : question
                    ? t(
                        "仅查询当前机构记录，不建立方案。",
                        "Read-only check in this office. No plan will be created.",
                      )
                    : action === "mail"
                      ? t(
                          "原文中的编号仅作为委托内容。先核对方案，再确认行动。",
                          "Reference numbers stay in the pasted enquiry. Review the plan before confirming any action.",
                        )
                      : route === "inbox"
                        ? t(
                            "按来件编号读取收件箱中的原始内容。",
                            "Uses the original message in your inbox.",
                          )
                        : t(
                            "先生成待核对方案，确认行动后才写入业务。",
                            "Prepare a plan for review. No action until you confirm.",
                          )}
            </div>
          )
        )}
        {provider && (
          <Flag>
            {t(
              "仅发送本次输入或指定来件的主题和正文至 " +
                providerTitle(workspace.ai_provider, t) +
                "。请先确认可共享这些资料。",
              "Only this text or the selected mail subject and body goes to " +
                providerTitle(workspace.ai_provider, t) +
                ". Check permission before proceeding.",
            )}
          </Flag>
        )}
        {!!error && (
          <Flag danger>
            {error}
            {failedSource && failedSource === text && quote && !provider && (
              <div className="actions">
                <button
                  className="btn tiny"
                  disabled={busy || exceeds}
                  type="button"
                  onClick={() =>
                    propose(
                      {
                        text,
                        strategy,
                        use_history: history,
                        ...(action === "mail" ? { as_enquiry: true } : {}),
                      },
                      false,
                    )
                  }
                >
                  {t("改用本地解析", "Continue locally")}
                </button>
              </div>
            )}
          </Flag>
        )}
      </form>
    </>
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
            {leads.includes(workspace.role) && (
              <Link className="btn" to="/analytics?report=intake">
                {t("收件分办", "Intake decisions")} <ArrowUpRight size={15} />
              </Link>
            )}
            {(leads.includes(workspace.role) || workspace.role === "auditor") && (
              <Link className="btn" to="/quality">
                {t("AI 质量与成效", "AI quality & outcomes")}
                <ArrowUpRight size={15} />
              </Link>
            )}
            {(leads.includes(workspace.role) || workspace.role === "auditor") && (
              <Link className="btn" to="/analytics?report=advice">
                {t("建议成效分析", "Decision outcomes")} <ArrowUpRight size={15} />
              </Link>
            )}
            {(leads.includes(workspace.role) || workspace.role === "auditor") && (
              <Link className="btn" to="/analytics?report=modeluse">
                {t("模型调用", "Model requests")} <ArrowUpRight size={15} />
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
