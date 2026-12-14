// SPDX-FileCopyrightText: 2026 yangbobo2021
import { staff } from "./labels"
import { commercial, leads } from "./labels"
import { useState, useEffect, useRef } from "react"
import { Link } from "react-router-dom"
import {
  ArrowUp,
  ArrowUpRight,
  ChartColumn,
  PackageSearch,
  Ship,
  Sparkles,
  ShieldCheck,
  X,
} from "lucide-react"
import { useApp, useLang, type MenuRequest } from "./api"
import { money, sales } from "./labels"
import { Flag, Modal, Spinner } from "./ui"
import { Copy } from "./panels"
import { rateDraft } from "./editor"
import { Followups } from "./followups"
import type { Followup, Decision, Ref, RateOffer } from "./types"
import "./assistant.css"
import { EvidencePanel, type Proof } from "./questions/proof"
import { MetricCatalog } from "./questions/catalog"
import { TrackingForm, type TrackingKey } from "./questions/tracking"

interface Answer {
  proof?: Proof
  offers: RateOffer[]
  mode: string
  followups: Followup[]
  answer: string
  sources: (Decision | Ref)[]
}
interface Entry {
  query: string
  data?: Answer
  error?: string
}
function Source({ item, close }: { item: Ref | Decision; close: () => void }) {
  const { t } = useLang()
  const isDecision = (source: Ref | Decision): source is Decision => "path" in source
  return (
    <Link
      className="source"
      onClick={close}
      to={isDecision(item) ? item.path : "/" + item.kind + "/" + item.id}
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

export function Assistant({ context, close }: { context: MenuRequest; close: () => void }) {
  const { t, lang } = useLang(),
    { workspace: ws, api } = useApp()
  const [query, set] = useState(context.question || "")
  const [results, record] = useState<Entry[]>([])
  const [remote, enable] = useState(false)
  const [catalog, browse] = useState(false)
  const entry = useRef<HTMLButtonElement>(null)
  const [tracking, setTracking] = useState<TrackingKey>()
  const [scope, setScope] = useState<
    | (Pick<Proof, "title" | "options" | "context" | "tracking" | "preset" | "report" | "comparison"> & {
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
  const bottom = useRef<HTMLDivElement>(null)
  const [busy, toggle] = useState(false)
  const [job, setJob] = useState(context.shipment ? context : undefined)
  const controller = useRef<AbortController | null>(null)
  const form = useRef<HTMLFormElement>(null)
  const enabled = ws.ai && staff.includes(ws.role) && !scope?.comparison
  const prompts = job
    ? [
        t("运输进度", "Shipment status"),
        t("核实放行和交接", "Check release and handover"),
        t("下一节点还缺什么？", "Check next milestone"),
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
  useEffect(() => {
    if (context.runLocally && context.question) void request(context.question)
    return () => controller.current?.abort()
  }, [])
  async function runMetric(title: string, selection: Record<string, string>, carry: boolean) {
    await request(title, undefined, { selection, carry })
  }
  async function request(
    text: string,
    key?: TrackingKey,
    metric?: { selection: Record<string, string>; carry: boolean },
  ) {
    const question = text.trim()
    if (busy || !question) return
    toggle(true)
    if (!key && !metric) set("")
    const ctrl = new AbortController()
    controller.current = ctrl
    try {
      const data = await api<Answer>("assist", {
        signal: ctrl.signal,
        data: metric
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
                context: scope?.context || undefined,
                shipment: job?.shipment,
                mode: remote && enabled && !scope?.tracking ? "openai" : "local",
              },
      })
      if (!ctrl.signal.aborted) {
        record((items) => [...items, { query: question, data }])
        if (metric) browse(false)
        setScope(data.proof)
        setTracking(undefined)
        const match = data.sources.find((s) => s.kind === "shipments" && !("path" in s))
        if (data.proof) {
          const shipment = data.proof.shipment ?? data.proof.plan?.shipment
          setJob(shipment ? { shipment, number: data.proof.title } : undefined)
        } else if (match) setJob({ shipment: match.id, number: match.number })
      }
    } catch (e) {
      if (metric) throw e
      if (!ctrl.signal.aborted)
        record((items) => [...items, { query: question, error: (e as Error).message }])
    } finally {
      toggle(false)
    }
  }
  return (
    <Modal
      size="assistant"
      title={
        <>
          <Sparkles size={18} />
          {t("港序助手", "Portfold assistant")}
        </>
      }
      close={close}
    >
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
            disabled={!enabled || busy || !!tracking || scope?.tracking}
            className={remote && enabled && !tracking && !scope?.tracking ? "selected" : ""}
            title={
              scope?.comparison
                ? t("仅在本地查询分支", "Local office comparison")
                : !enabled
                  ? t("管理员尚未启用或无使用权限", "Disabled or unavailable")
                  : ""
            }
            onClick={() => enable(!remote)}
          >
            {scope?.comparison
              ? t("本地对照", "Local comparison")
              : tracking || scope?.tracking
                ? t("本地查件", "Local tracking")
                : remote && enabled
                  ? ws.model
                  : t("本地规则", "Local rules")}
            {enabled && !tracking && !scope?.tracking && (
              <span> · {remote ? t("切回本地", "Local") : t("切到 AI", "Use AI")}</span>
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
                setJob(undefined)
              }}
            >
              <span>{scope.title}</span>
              <X size={14} />
            </button>
          ) : job ? (
            <button className="selected" disabled={busy} onClick={() => setJob(undefined)}>
              <Ship size={14} />
              {job.number} ×
            </button>
          ) : (
            <span>{ws.name}</span>
          )}
        </div>
        <div className="chatlog" role="log">
          {!results.length && !busy && (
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
                    <small>
                      <Sparkles size={14} />{" "}
                      {entry.data.mode === "openai" ? ws.model : t("本地规则", "Local rules")}
                    </small>
                    <Copy value={entry.data.answer} />
                  </div>
                  <p className="prose">{entry.data.answer}</p>
                  {entry.data.proof && (
                    <EvidencePanel
                      proof={entry.data.proof}
                      busy={busy}
                      active={entry.data.proof === scope}
                      ask={request}
                      close={close}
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
              {t("正在核对业务记录…", "Reviewing records…")}
            </div>
          )}
          <div ref={bottom} />
        </div>
        <div className="chat-footer">
          {tracking ? (
            <TrackingForm current={tracking} busy={busy} change={setTracking} submit={request} />
          ) : (
            <>
              <div className="sources suggested-steps">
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
                {(scope?.options.length || scope?.tracking ? scope.options : prompts).map((text) => (
                  <button className="source" key={text} disabled={busy} onClick={() => request(text)}>
                    {text}
                  </button>
                ))}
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
                  onChange={(e) => set(e.target.value)}
                  placeholder={
                    scope?.context
                      ? t("追问业务或更正条件…", "Follow up or change filters…")
                      : job
                        ? t("询问这票业务…", "Ask about this shipment…")
                        : t("输入业务编号或问题…", "Shipment number or question…")
                  }
                />
                <button
                  type="submit"
                  className="btn primary"
                  aria-label={t("提问", "Ask")}
                  disabled={busy || !query.trim()}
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
                : remote && enabled
                  ? t(
                      "将向 OpenAI 发送问题和相关资料。报表识别仅发送问题，账单核对在本地进行。",
                      "OpenAI receives your question and context. Reports send the question only. Bill checks stay local.",
                    )
                  : t(
                      "仅查询本空间记录。不会修改数据或发送邮件。",
                      "Read-only workspace analysis. No emails sent.",
                    )}
          </small>
        </div>
      </div>
    </Modal>
  )
}
