// SPDX-FileCopyrightText: 2026 yangbobo2021
import { staff } from "./labels"
import { commercial, leads } from "./labels"
import { useState, useEffect, useLayoutEffect, useRef } from "react"
import { Link } from "react-router-dom"
import {
  ArrowUp,
  ArrowUpRight,
  ChartColumn,
  PackageSearch,
  Ship,
  SlidersHorizontal,
  Sparkles,
  ShieldCheck,
  X,
} from "lucide-react"
import { useApp, useLang, type MenuRequest } from "./api"
import { money, sales } from "./labels"
import { Flag, Spinner } from "./ui"
import { Copy } from "./panels"
import { rateDraft } from "./editor"
import { Followups } from "./followups"
import type { Decision, Ref, RateOffer } from "./types"
import "./assistant.css"
import { EvidencePanel, type Proof } from "./questions/proof"
import { MetricCatalog } from "./questions/catalog"
import { TrackingForm, type TrackingKey } from "./questions/tracking"

import { availability, Fallback, NextReads, Origin, providerTitle, ToolTrace } from "./companion/model"
import { BusinessAnswer } from "./companion/guidance"
import { ContextPanel } from "./companion/context"
import { useAgentPreferences } from "./companion/preferences"
import { useChatMode } from "./companion/chatMode"
import { Frame } from "./companion/frame"
import { SelectedJob } from "./companion/selection"
import { Capture } from "./companion/input"
import { useTask } from "./companion/useTask"
import { useDesk } from "./companion/view"
import type { Entry, Thread } from "./companion/types"

function Source({ item, close }: { item: Ref | Decision; close: () => void }) {
  const { t } = useLang()
  const isDecision = (source: Ref | Decision): source is Decision => "path" in source
  return (
    <Link
      className="source"
      onClick={close}
      to={isDecision(item) ? item.path : item.url || "/" + item.kind + "/" + item.id}
    >
      {item.number} {isDecision(item) ? t(...item.label) : ""}
      <ArrowUpRight size={12} />
    </Link>
  )
}
function RateOption({ row, close }: { row: RateOffer; close: () => void }) {
  const { open, workspace } = useApp()
  const { t } = useLang()
  const label =
    row.cheapest && row.fastest
      ? t("最低买价 · 最快", "Lowest cost · Fastest")
      : row.cheapest
        ? t("最低买价", "Lowest cost")
        : t("最快", "Fastest")
  const draft = () => {
    close()
    open({
      kind: "quotes",
      initial: { ...rateDraft(row), quantity: row.known_quantity ? row.quantity : "" },
    })
  }
  return (
    <div className="rate-offer">
      <div className="section-header">
        <strong>
          {row.carrier} · {row.transit_days}
          {t(" 天", " days")}
        </strong>
        <span>{label}</span>
      </div>
      <small>
        {row.origin} → {row.destination} · {row.quantity} × {row.equipment} · {t("有效至", "Until")}{" "}
        {row.valid_until}
      </small>
      <div className="offer-figures">
        <div>
          {t("总买价", "Total buy")}
          <b>
            {row.currency} {money(row.buy_total, row.currency)}
          </b>
        </div>
        <div>
          {t("总卖价", "Total sell")}
          <b>
            {row.currency} {money(row.sell_total, row.currency)}
          </b>
        </div>
      </div>
      {row.fastest && !row.cheapest && (
        <p>
          {t(
            "比最低买价快 " + row.days_saved + " 天，成本增加 ",
            row.days_saved + " days faster than the lowest cost option. Additional cost ",
          )}
          {row.currency} {money(row.savings, row.currency)}
        </p>
      )}
      <div className="section-header">
        <Link className="link" to={"/rates/" + row.id} onClick={close}>
          {row.number} ↗
        </Link>
        {sales.includes(workspace.role) && (
          <button type="button" className="btn" onClick={draft}>
            {t("带入报价", "Prepare quote")} <ArrowUpRight size={13} />
          </button>
        )}
      </div>
    </div>
  )
}

export function Assistant({
  context,
  close: onClose,
  collapse: onCollapse,
  hidden,
}: {
  context: MenuRequest
  close: () => void
  collapse: () => void
  hidden: boolean
}) {
  const { t, lang } = useLang(),
    { workspace: ws, session } = useApp()
  const task = useTask()
  const desk = useDesk()
  const [carry, continueWith] = useState(true)
  const view = desk.view
  const close = () => {
    void task
      .flush()
      .then(onClose)
      .catch(() => {})
  }
  const collapse = () => {
    void task
      .flush()
      .then(onCollapse)
      .catch(() => {})
  }
  const leaveWorklist = () => {
    if (window.matchMedia("(max-width: 999px)").matches) collapse()
  }
  const [query, set] = useState(context.question || "")
  const [results, record] = useState<Entry[]>([])
  const mode = useChatMode()
  const preferences = useAgentPreferences()
  const [profile, displayProfile] = useState(false)
  const [localEdit, editLocally] = useState(false)
  const [enquiryDraft, intake] = useState(!!context.enquiryDraft)
  const [catalog, browse] = useState(false)
  const entry = useRef<HTMLButtonElement>(null)
  const [tracking, setTracking] = useState<TrackingKey>()
  const [scope, setScope] = useState<
    | (Pick<
        Proof,
        "title" | "options" | "context" | "tracking" | "preset" | "report" | "comparison" | "agenda"
      > & {
        intro?: string
      })
    | undefined
  >(
    context.comparison
      ? {
          ...context.comparison,
          comparison: true,
          options: [
            t("哪些分支变化最大？", "Which offices changed most?"),
            t("本期最高？", "Highest this period?"),
            t("按地区比较", "Compare by region"),
          ],
        }
      : context.report
        ? {
            ...context.report,
            options: [
              t("哪些变化最大？", "Biggest changes?"),
              t("查看来源", "Show sources"),
              t("重新核对", "Refresh"),
              t("换成上月", "Last month instead"),
            ],
          }
        : undefined,
  )
  const latest = useRef<HTMLDivElement>(null)
  const revealOnReturn = useRef(false)
  const bottom = useRef<HTMLDivElement>(null)
  const [busy, toggle] = useState(false)
  const [job, setJob] = useState(context.shipment ? context : undefined)
  const controller = useRef<AbortController | null>(null)
  const form = useRef<HTMLFormElement>(null)
  function resume(item?: Thread) {
    intake(false)
    displayProfile(false)
    const messages: Entry[] = []
    for (const turn of item?.turns || []) {
      if (turn.kind === "answer" && turn.answer && turn.instruction)
        messages.push({ query: turn.instruction, data: turn.answer })
      if (turn.kind === "handoff" && turn.instruction) messages.push({ query: turn.instruction })
    }
    const last = messages.at(-1)?.data
    record(messages)
    set(item?.draft.question || "")
    continueWith(true)
    setScope(last?.proof)
    setJob(undefined)
    editLocally(false)
    setTracking(undefined)
    browse(false)
  }
  const activeThread = useRef<string | undefined>(undefined)
  useEffect(() => {
    if (activeThread.current && !task.thread) resume()
    activeThread.current = task.thread?.uid
  }, [task.thread?.uid])
  const pageKey = JSON.stringify([view.kind, view.route, view.selected, view.filters])
  const previous = useRef(pageKey)
  useEffect(() => {
    if (previous.current === pageKey) return
    previous.current = pageKey
    setJob(undefined)
    // A personal agenda is independent of the page opened to check its source.
    setScope((last) => (last?.agenda ? last : undefined))
  }, [pageKey])
  function write(text: string) {
    set(text)
    task.amend({ question: text })
  }
  const localReason = availability(ws, !!session.sandbox, t)
  const enabled = !localReason && !!ws.chat_scope && !scope?.comparison
  const provider = providerTitle(ws.ai_provider, t)
  const modelSelected = !!(
    mode.remote &&
    enabled &&
    !tracking &&
    !scope?.tracking &&
    !localEdit &&
    !enquiryDraft
  )
  const picked =
    carry && !scope && !job && view.selected?.length === 1 && view.selected[0].kind === "shipments"
      ? view.selected[0]
      : undefined
  const trial =
    ws.training &&
    session.sandbox &&
    commercial.includes(ws.role) &&
    !scope &&
    !job &&
    !picked &&
    !results.length &&
    !query.trim()
      ? t(
          "今年中国出口美国、DDP、毛利率低于 5%、目的港费用超过原预估 20% 的空运业务",
          "Show this year air exports from China to the US, DDP, gross margin below 5%, destination costs over the initial estimate by 20%",
        )
      : ""
  const prompts =
    job || picked
      ? [
          t("运输进度", "Shipment status"),
          t("核实放行和交接", "Check release and handover"),
          ...(picked && !results.length ? [] : [t("下一节点还缺什么？", "Check next milestone")]),
          t("这票还有哪些待办和风险？", "Review this job and its risks"),
          ...(staff.includes(ws.role) || ws.role === "auditor"
            ? [t("客户工单和补件等谁跟进？", "Who is handling customer requests?")]
            : []),
          ...(leads.includes(ws.role) ? [t("这票能结案吗？", "Can I close this shipment?")] : []),
          t("草拟客户进度邮件", "Draft a status email"),
          ...(commercial.includes(ws.role) ? [t("查看全部收付", "Show all payments")] : []),
        ]
      : [
          t("今天优先处理什么？", "What needs attention today?"),
          t("安排我未来三天的工作", "Plan my work for the next three days"),
          t("打开空运出口单票", "Open air export shipments"),
          t("本月票量按运输方式", "Shipment volume this month by mode"),
          ...(!commercial.includes(ws.role)
            ? [t("近30天到达准点率按承运人", "Arrival punctuality by carrier for the last 30 days")]
            : []),
          ...(commercial.includes(ws.role)
            ? [
                t("本月的预计毛利是多少？", "Margin this month by currency"),
                t("上海到汉堡 2 × 40HQ 运价对比", "Compare rates Shanghai to Hamburg 2 × 40HQ"),
              ]
            : []),
        ]
  useEffect(() => {
    if (!busy && latest.current) latest.current.scrollIntoView({ block: "start" })
    else bottom.current?.scrollIntoView({ block: "end" })
  }, [results, busy])
  // On a phone navigation closes the sheet before React can scroll its hidden log.
  // Reveal that one reply on return. A normal collapse keeps the user's reading position.
  useLayoutEffect(() => {
    if (!hidden && task.tab === "chat" && revealOnReturn.current && latest.current) {
      latest.current.scrollIntoView({ block: "start" })
      revealOnReturn.current = false
    }
  }, [hidden, task.tab])
  useEffect(() => {
    const size = window.matchMedia("(max-width: 999px)")
    const anchor = () => {
      if (!hidden && task.tab === "chat") latest.current?.scrollIntoView({ block: "start" })
    }
    size.addEventListener("change", anchor)
    return () => size.removeEventListener("change", anchor)
  }, [hidden, task.tab])
  useEffect(() => {
    if (context.evidence) task.show("evidence")
    if (context.resume)
      void task
        .restore(context.resume)
        .then((item) => {
          resume(item)
          if (item.proposal || item.steps.length || item.draft.action) task.show("work")
        })
        .catch(() => {})
    if (context.runLocally && context.question)
      void request(context.question, undefined, undefined, "local")
    return () => controller.current?.abort()
  }, [])
  async function runMetric(title: string, selection: Record<string, string>, carry: boolean) {
    await request(title, undefined, { selection, carry })
  }
  async function request(
    text: string,
    key?: TrackingKey,
    metric?: { selection: Record<string, string>; carry: boolean },
    source: "chat" | "choice" | "local" | "plan" = "chat",
  ) {
    const question = text.trim()
    if (busy || !question || task.thread?.state === "done") return
    toggle(true)
    if (!key && !metric) set("")
    const ctrl = new AbortController()
    controller.current = ctrl
    try {
      const localChoice = source === "choice"
      const external = modelSelected && source === "chat" && !key && !metric
      const prefs =
        !key &&
        !metric &&
        (source === "chat" || source === "plan") &&
        !scope?.tracking &&
        !scope?.comparison &&
        !localEdit
          ? preferences.options(external)
          : undefined
      const include = metric ? metric.carry : !key && carry && !localChoice
      const active =
        job?.shipment && !view.selected?.length && !metric && !key
          ? { ...view, selected: [{ kind: "shipments", id: job.shipment }] }
          : view
      const data = await task.ask(
        metric
          ? {
              selection: metric.selection,
              lang,
              purpose: "metric",
              mode: "local",
              context: metric.carry ? scope?.context : undefined,
            }
          : key
            ? { ...key, lang, purpose: "track", mode: "local" }
            : {
                question,
                lang,
                context: !localChoice ? scope?.context || undefined : undefined,
                shipment: !localChoice ? job?.shipment : undefined,
                mode: external ? ws.ai_provider : "local",
                chat_scope: external ? ws.chat_scope : undefined,
              },
        question,
        active,
        include,
        ctrl.signal,
        prefs,
        external
          ? () =>
              mode.current() &&
              (!prefs?.share_counts || preferences.allowed()) &&
              (!prefs?.review_steps || preferences.mayReview())
          : undefined,
      )
      if (!ctrl.signal.aborted) {
        continueWith(true)
        intake(false)
        if (!key && !metric) editLocally(false)
        if (data.moved && window.matchMedia("(max-width: 999px)").matches) {
          revealOnReturn.current = true
          collapse()
        }
        if (data.interaction?.draft) task.show("work")
        else if (data.interaction?.view.evidence?.length) task.show("evidence")
        record((items) => [...items, { query: question, data }])
        if (metric) browse(false)
        if (!data.guidance) setScope(data.proof)
        setTracking(undefined)
        const match = data.sources.find((s) => s.kind === "shipments" && !("path" in s))
        if (data.interaction || localChoice) setJob(undefined)
        else if (data.proof) {
          const shipment = data.proof.shipment ?? data.proof.plan?.shipment
          setJob(shipment ? { shipment, number: data.proof.title } : undefined)
        } else if (match) setJob({ shipment: match.id, number: match.number })
      }
    } catch (e) {
      task.fail("")
      if (metric) throw e
      if (!key && !ctrl.signal.aborted) set(question)
      if (!ctrl.signal.aborted)
        record((items) => [...items, { query: question, error: (e as Error).message }])
    } finally {
      toggle(false)
    }
  }
  const suggestions = (
    scope?.options.length || scope?.tracking
      ? scope.options
      : results.at(-1)?.data?.guidance?.options.length
        ? []
        : prompts
  ).map((text) => (
    <button className="source" key={text} disabled={busy} onClick={() => request(text)}>
      {text}
    </button>
  ))
  return (
    <Frame task={task} busy={busy} close={close} collapse={collapse} hidden={hidden} resume={resume}>
      {catalog && (
        <MetricCatalog
          busy={busy}
          office={ws.name}
          prior={scope?.report?.scope ?? scope?.preset}
          from={scope?.title || job?.number}
          back={() => {
            browse(false)
            requestAnimationFrame(() => entry.current?.focus())
          }}
          submit={runMetric}
        />
      )}
      <div className="copilot" style={catalog ? { display: "none" } : undefined}>
        <div className="context-line">
          <button
            disabled={!enabled || busy || !!tracking || scope?.tracking || enquiryDraft}
            className={modelSelected ? "selected" : ""}
            aria-pressed={modelSelected}
            title={
              scope?.comparison
                ? t("仅在本地查询分支", "Local office comparison")
                : !enabled
                  ? localReason
                  : provider + " · " + ws.model
            }
            onClick={() => {
              editLocally(false)
              if (modelSelected) {
                preferences.share(false)
                preferences.review(false)
              }
              mode.choose(!modelSelected)
            }}
          >
            {enquiryDraft
              ? t("本地收件", "Local intake")
              : scope?.comparison
                ? t("本地对照", "Local comparison")
                : tracking || scope?.tracking
                  ? t("本地查件", "Local tracking")
                  : modelSelected
                    ? ws.model
                    : t("本地规则", "Local rules")}
            {enabled && !enquiryDraft && !tracking && !scope?.tracking && (
              <span> · {modelSelected ? t("切回本地", "Local") : t("切到 AI", "Use AI")}</span>
            )}
          </button>
          {scope ? (
            <button
              className="selected basis-reset"
              type="button"
              aria-label={t("清除上下文", "Clear context")}
              title={t("清除上下文", "Clear context")}
              disabled={busy}
              onClick={() => {
                setScope(undefined)
                continueWith(false)
                setJob(undefined)
              }}
            >
              <span>{scope.title}</span>
              <X size={14} />
            </button>
          ) : job ? (
            <button
              className="selected"
              disabled={busy}
              onClick={() => {
                continueWith(false)
                setJob(undefined)
              }}
            >
              <Ship size={14} />
              {job.number} ×
            </button>
          ) : (
            <span>
              {view.selected?.length
                ? t("已选 " + view.selected.length + " 条", view.selected.length + " selected")
                : ws.name}
            </span>
          )}
          {!tracking && !scope?.tracking && !scope?.comparison && (
            <button
              type="button"
              disabled={busy}
              className="pf-context-toggle"
              aria-expanded={profile}
              aria-label={t("问答上下文", "Chat context")}
              title={t("核对身份、时间和资料范围", "Check identity, time and data sharing")}
              onClick={() => displayProfile(!profile)}
            >
              <SlidersHorizontal size={14} />
              <span>{t("上下文", "Context")}</span>
            </button>
          )}
        </div>
        {profile && (
          <ContextPanel
            task={task}
            preferences={preferences}
            remote={modelSelected}
            provider={provider}
            view={view}
            carry={carry}
            close={() => displayProfile(false)}
          />
        )}
        {!profile && !modelSelected && !tracking && !scope?.tracking && !scope?.comparison && (
          <div className="pf-model-state">
            <span>
              {enquiryDraft
                ? t(
                    "在冒号后粘贴或口述客户原话。先拟草稿，确认后登记。",
                    "Paste or dictate after the colon. Confirm the draft before intake.",
                  )
                : localReason ||
                  (localEdit
                    ? t("本次字段复查在本地完成", "This field review stays local")
                    : t("本地问答，可切换到 ", "Local chat. Switch to ") + provider + " " + ws.model)}
            </span>
            {!enquiryDraft && ws.role === "admin" && !session.sandbox && (
              <Link to="/settings#assistant-model" onClick={collapse}>
                {t("连接设置", "Model settings")}
              </Link>
            )}
          </div>
        )}
        <div className="chatlog" role="log" hidden={profile}>
          {task.thread?.more && (
            <button
              className="plain link"
              onClick={() =>
                void task
                  .more()
                  .then((item) => {
                    if (item)
                      record([
                        ...item.turns
                          .filter(
                            (r) =>
                              r.sequence < (task.thread?.turns[0]?.sequence || 0) &&
                              r.kind === "answer" &&
                              r.answer,
                          )
                          .map((r) => ({ query: r.instruction || "", data: r.answer })),
                        ...results,
                      ])
                  })
                  .catch((e) => task.fail(e.message))
              }
            >
              {t("加载更早的记录", "Load earlier activity")}
            </button>
          )}
          {!results.length && !busy && picked && (
            <SelectedJob
              key={picked.id}
              id={picked.id}
              read={request}
              evidence={() => task.show("evidence")}
              assign={
                staff.includes(ws.role) && !task.current.draft?.action && task.thread?.state !== "done"
              }
            />
          )}
          {!results.length && !busy && !picked && (
            <div className="greeting">
              <div>
                <Sparkles size={29} />
              </div>
              <h2>
                {scope?.intro
                  ? scope.title
                  : job
                    ? t("一起核对这票业务", "Review this shipment")
                    : t("先看哪些业务？", "Where should we start?")}
              </h2>
              <p>
                {scope?.intro ? (
                  <>
                    {scope.intro}
                    <br />
                    {scope.comparison
                      ? t(
                          "沿用选定机构和期间，按各处当地日期复核。",
                          "Use selected offices and dates in each local time zone.",
                        )
                      : t(
                          "沿用报表总计的筛选和计价条件。只影响明细的下钻不会带入。",
                          "Uses the report filters and valuation. Detail-only selections do not narrow the total.",
                        )}
                  </>
                ) : job ? (
                  t(
                    "查看计划、单证差异和待办，或根据已记录的节点起草客户邮件。",
                    "Check milestones, discrepancies and tasks, or draft a customer update.",
                  )
                ) : !commercial.includes(ws.role) ? (
                  t(
                    "查看异常，或用主分单、客户参考号和箱号追查进度。",
                    "Review exceptions or track a shipment by waybill, customer reference or container.",
                  )
                ) : (
                  t(
                    "用主分单、箱号或客户参考号查件，也可以核对账单、比较运价和分析经营指标。",
                    "Track a shipment by waybill, container or client reference. Check bills, compare rates or review performance.",
                  )
                )}
              </p>
            </div>
          )}
          {results.map((entry, i) => (
            <div className="exchange" key={i} ref={i === results.length - 1 ? latest : null}>
              <p className="prompt">{entry.query}</p>
              {entry.error && (
                <>
                  <Flag danger>{entry.error}</Flag>
                  <button className="plain link" onClick={() => set(entry.query)}>
                    {t("重新编辑", "Edit question")}
                  </button>
                </>
              )}
              {entry.data && (
                <div className="answer">
                  <div className="section-header">
                    <Origin reply={entry.data} leave={leaveWorklist} />
                    <Copy value={entry.data.answer} />
                  </div>
                  {entry.data.degraded && <Fallback reply={entry.data} />}
                  <BusinessAnswer reply={entry.data} leave={leaveWorklist} task={task} />
                  <ToolTrace reply={entry.data} />
                  {i === results.length - 1 && (
                    <NextReads
                      reply={entry.data}
                      disabled={busy || !!query.trim() || task.thread?.state === "done"}
                      onChoose={(title) => void request(title, undefined, undefined, "choice")}
                    />
                  )}
                  {entry.data.suggestion && (
                    <div className="actions">
                      <button
                        type="button"
                        className="btn"
                        disabled={busy || !!query.trim() || task.thread?.state === "done"}
                        onClick={() => {
                          setTracking(undefined)
                          editLocally(true)
                          write(entry.data!.suggestion!.question)
                          requestAnimationFrame(() => form.current?.querySelector("textarea")?.focus())
                        }}
                      >
                        {t("用建议字段编辑问题", "Edit with suggested field")}
                      </button>
                    </div>
                  )}
                  {entry.data.moved === false && (
                    <p className="muted" role="status">
                      {t(
                        "你已切换视图，保留了当前页面。",
                        "You changed views. Your current page was kept.",
                      )}
                    </p>
                  )}
                  {entry.data.interaction && !entry.data.agent?.goals?.some((row) => row.navigation) && (
                    <div className="actions">
                      {entry.data.interaction.draft ? (
                        <button className="btn" onClick={() => task.show("work")}>
                          {t("核对草稿", "Review draft")}
                        </button>
                      ) : (
                        <button
                          className="btn"
                          onClick={() => void task.reopen(entry.data!.interaction!.view, leaveWorklist)}
                        >
                          {t("重开视图", "Reopen view")}
                        </button>
                      )}
                    </div>
                  )}
                  {entry.data.proof &&
                    !entry.data.proof.destination &&
                    (!entry.data.proof.definitions?.length || entry.data.proof.live_answer) && (
                      <EvidencePanel
                        proof={entry.data.proof}
                        busy={busy}
                        active={entry.data.proof === scope}
                        ask={request}
                        planAction={
                          i === results.length - 1 && !query.trim() && task.thread?.state !== "done"
                            ? (text) => void request(text, undefined, undefined, "plan")
                            : undefined
                        }
                        close={
                          entry.data.proof.agenda || entry.data.proof.to?.startsWith("/rfqs")
                            ? leaveWorklist
                            : close
                        }
                      />
                    )}
                  {entry.data.offers.map((rate) => (
                    <RateOption key={rate.id} row={rate} close={close} />
                  ))}
                  <Followups items={entry.data.followups} close={close} />
                  {entry.data.offers.length === 0 && entry.data.sources.length > 0 && (
                    <div className="sources">
                      {entry.data.sources.map((source, n) => (
                        <Source key={n} close={close} item={source} />
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
          {busy && (
            <div className="actions muted">
              <Spinner />
              {modelSelected
                ? t("正在处理问题…", "Working on your question…")
                : t("正在核对业务记录…", "Reviewing records…")}
            </div>
          )}
          <div ref={bottom} />
        </div>
        <div className="chat-footer" hidden={profile}>
          {tracking ? (
            <TrackingForm current={tracking} busy={busy} change={setTracking} submit={request} />
          ) : (
            <>
              <div
                key={scope?.agenda ? "agenda-" + results.length : "general"}
                className="sources suggested-steps"
                data-worklist={scope?.agenda ? "active" : undefined}
              >
                {scope?.agenda && suggestions}
                {trial && (
                  <button
                    type="button"
                    className="source trace-open"
                    title={trial}
                    disabled={busy}
                    onClick={() => request(trial)}
                  >
                    <ChartColumn size={14} />
                    {t("试查 DDP 空运毛利", "Try DDP air margin")}
                  </button>
                )}
                {!scope?.comparison && (
                  <>
                    <button
                      type="button"
                      className="source trace-open"
                      disabled={busy}
                      onClick={() => setTracking({ kind: "any", value: "" })}
                    >
                      <PackageSearch size={14} />
                      {t("按编号查件", "Track by reference")}
                    </button>
                    <button
                      ref={entry}
                      type="button"
                      className="source trace-open"
                      disabled={busy}
                      onClick={() => browse(true)}
                    >
                      <ChartColumn size={14} />
                      {t("查找指标", "Find a measure")}
                    </button>
                  </>
                )}
                {!scope?.agenda && suggestions}
              </div>
              <form
                ref={form}
                onSubmit={(e) => {
                  e.preventDefault()
                  void request(query)
                }}
              >
                <textarea
                  aria-label={t("业务问题", "Business question")}
                  value={query}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault()
                      form.current?.requestSubmit()
                    }
                  }}
                  maxLength={1500}
                  onChange={(e) => write(e.target.value)}
                  placeholder={
                    scope?.context
                      ? t("追问业务或更正条件…", "Follow up or change filters…")
                      : job || picked
                        ? t("询问这票业务…", "Ask about this shipment…")
                        : t("输入业务编号或问题…", "Shipment number or question…")
                  }
                />
                <div className="pf-capture">
                  <Capture
                    onText={(text) => write((query ? query + " " : "") + text)}
                    disabled={busy || task.thread?.state === "done"}
                  />
                </div>
                <button
                  type="submit"
                  className="btn primary"
                  aria-label={t("提问", "Ask")}
                  disabled={busy || !query.trim() || task.thread?.state === "done"}
                >
                  <ArrowUp size={18} />
                </button>
              </form>
            </>
          )}
          <small>
            <ShieldCheck size={14} />
            {scope?.comparison
              ? t(
                  "仅在本地复核当前有权限的所选机构，不修改业务。",
                  "Local read-only checks for selected offices with current access.",
                )
              : tracking || scope?.tracking
                ? t(
                    "查件仅在本机构进行。不会修改记录或发送通知。",
                    "Local records only. No changes or notifications.",
                  )
                : modelSelected
                  ? t(
                      provider +
                        " 可接收问题、时间、岗位、视图和计划摘要。" +
                        (preferences.sharing ? "已共享工作量计数。" : "工作量计数留在本地。") +
                        (preferences.reviewing
                          ? "已允许工具回查，每轮最多两次请求。"
                          : "可在上方核对上下文。"),
                      provider +
                        " receives questions, time, role, view and plan context. " +
                        (preferences.sharing ? "Counts shared." : "Counts stay local.") +
                        (preferences.reviewing
                          ? " Tool review on. Two requests at most."
                          : " Review in Context."),
                    )
                  : t(
                      "对话和草稿在本机构留存。业务变更需预览确认。",
                      "Chats and drafts are saved in this workspace. Changes need review.",
                    )}
          </small>
        </div>
      </div>
    </Frame>
  )
}
