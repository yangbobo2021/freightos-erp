// SPDX-FileCopyrightText: 2026 yangbobo2021
import { staff } from "./labels"
import { commercial } from "./labels"
import { useState, useEffect, useRef } from "react"
import { Link } from "react-router-dom"
import { ArrowUp, ArrowUpRight, Ship, Sparkles, ShieldCheck } from "lucide-react"
import { useApp, useLang, type MenuRequest } from "./api"
import { decisionPath, decisions, money, sales } from "./labels"
import { Flag, Modal, Spinner } from "./ui"
import { Copy } from "./panels"
import { rateDraft } from "./editor"
import { Followups } from "./followups"
import type { Followup, Decision, Ref, RateOffer } from "./types"
import "./assistant.css"

interface Answer {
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
  const isDecision = (source: Ref | Decision): source is Decision => source.kind in decisions
  return (
    <Link
      className="source"
      onClick={close}
      to={isDecision(item) ? decisionPath(item) : "/" + item.kind + "/" + item.id}
    >
      {item.number} {isDecision(item) ? t(...decisions[item.kind]) : ""}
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
  const bottom = useRef<HTMLDivElement>(null)
  const [busy, toggle] = useState(false)
  const [job, setJob] = useState(context.shipment ? context : undefined)
  const controller = useRef<AbortController | null>(null)
  const form = useRef<HTMLFormElement>(null)
  const enabled = ws.ai && staff.includes(ws.role)
  const prompts = job
    ? [
        t("这票还有哪些待办和风险？", "Review this job and its risks"),
        t("草拟客户进度邮件", "Draft a status email"),
      ]
    : [
        t("今天优先处理什么？", "What needs attention today?"),
        ...(commercial.includes(ws.role)
          ? [
              t("本月的预计毛利是多少？", "Margin this month by currency"),
              t("上海到汉堡 2 × 40HQ 运价对比", "Compare rates Shanghai to Hamburg 2 × 40HQ"),
            ]
          : []),
      ]
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" })
  }, [results, busy])
  useEffect(() => () => controller.current?.abort(), [])
  async function request(text: string) {
    const question = text.trim()
    if (busy || !question) return
    toggle(true)
    set("")
    const ctrl = new AbortController()
    controller.current = ctrl
    try {
      const data = await api<Answer>("assist", {
        signal: ctrl.signal,
        data: { question, lang, shipment: job?.shipment, mode: remote && enabled ? "openai" : "local" },
      })
      if (!ctrl.signal.aborted) {
        record((items) => [...items, { query: question, data }])
        const match = data.sources.find((s) => s.kind === "shipments")
        if (match) setJob({ shipment: match.id, number: match.number })
      }
    } catch (e) {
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
      <div className="copilot">
        <div className="context-line">
          <button
            disabled={!enabled || busy}
            className={remote && enabled ? "selected" : ""}
            title={!enabled ? t("管理员尚未启用或无使用权限", "Disabled or unavailable") : ""}
            onClick={() => enable(!remote)}
          >
            {remote && enabled ? ws.model : t("本地规则", "Local rules")}
            {enabled && <span> · {remote ? t("切回本地", "Local") : t("切到 AI", "Use AI")}</span>}
          </button>
          {job ? (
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
                {job
                  ? t("一起核对这票业务", "Review this shipment")
                  : t("先看哪些业务？", "Where should we start?")}
              </h2>
              <p>
                {job
                  ? t(
                      "查看计划、单证差异和待办，或根据已记录的节点起草客户邮件。",
                      "Check milestones, discrepancies and tasks, or draft a customer update.",
                    )
                  : !commercial.includes(ws.role)
                    ? t("查看异常或输入单票编号查询进度。", "Review exceptions or enter a shipment ID.")
                    : t(
                        "查看异常和毛利、比较航线运价，或输入单票编号查询进度。",
                        "Review exceptions and margins, compare freight rates or enter a shipment ID.",
                      )}
              </p>
            </div>
          )}
          {results.map((entry, i) => (
            <div className="exchange" key={i}>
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
          <div className="sources">
            {prompts.map((text) => (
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
                job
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
          <small>
            <ShieldCheck size={14} />
            {remote && enabled
              ? t(
                  "本次问题与业务上下文将发送给 OpenAI。请核实回答。",
                  "Your question and context go to OpenAI. Check answers.",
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
