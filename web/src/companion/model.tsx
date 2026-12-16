// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { CheckCircle2, Cloud, CornerDownRight, HardDrive, Radio } from "lucide-react"
import { useApp, useLang } from "../api"
import { auditors, staff, type T } from "../labels"
import type { Workspace } from "../types"
import { Flag, Spinner } from "../ui"
import { failureMessage, stageName } from "./diagnostics"
import type { Answer } from "./types"

export function providerTitle(provider: string, t: T) {
  if (provider === "bigmodel") return t("智谱", "Zhipu")
  if (provider === "openai") return "OpenAI"
  return t("外部模型", "External model")
}

export function availability(ws: Workspace, sandbox: boolean, t: T) {
  if (sandbox) return t("隔离试用仅在本地运行", "This sandbox stays local")
  if (!staff.includes(ws.role)) return t("当前岗位仅可本地查询", "Your role has local access only")
  if (ws.ai_training_only && !ws.training)
    return t("测试模型仅供培训空间使用", "Test model available in training only")
  if (!ws.provider) return t("服务器未配置外部模型", "No external model configured")
  if (ws.ai_reconfirm)
    return t("新服务商待管理员确认", "Administrator approval needed for this provider")
  if (!ws.ai) return t("本机构尚未启用 " + ws.model, ws.model + " is not enabled for this office")
  return ""
}

export function ModelCheck() {
  const { api, workspace: ws } = useApp()
  const { t, lang } = useLang()
  const [busy, setBusy] = useState(false)
  const [checked, setChecked] = useState("")
  const [failure, setFailure] = useState("")
  async function run() {
    if (busy || !ws.ai) return
    setChecked("")
    setFailure("")
    setBusy(true)
    try {
      const reply = await api<{ mode: string; answer: string }>("assist", {
        data: { mode: ws.ai_provider, question: t("你好", "Hello"), lang },
      })
      if (!reply.answer || reply.mode !== ws.ai_provider)
        throw Error(t("未收到所选服务商的答复。", "No response from the selected provider."))
      setChecked(new Date().toLocaleTimeString(lang === "zh" ? "zh-CN" : "en"))
    } catch (e) {
      setFailure((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="pf-check-model">
      <button type="button" className="btn" disabled={busy} onClick={() => void run()}>
        {busy ? <Spinner /> : <Radio size={15} />}{" "}
        {busy ? t("正在连接…", "Connecting…") : t("测试模型连接", "Test model connection")}
      </button>
      <p className="hint">
        {t(
          "仅发送固定问候和功能选项，可能产生一次 API 费用。测试不会切换助手的问答模式。",
          "Sends a greeting and feature options only. One API charge may apply. Testing does not change your chat mode.",
        )}
      </p>
      <div role="status" aria-live="polite">
        {checked && (
          <p className="pf-connected">
            <CheckCircle2 size={15} />
            {ws.model} · {t("已通过回复校验", "Response verified")} · {checked}
          </p>
        )}
        {failure && <Flag danger>{failure}</Flag>}
      </div>
    </div>
  )
}

export function Fallback({ reply }: { reply: Answer }) {
  const { t } = useLang()
  const call = reply.model_call
  return (
    <Flag>
      {call && <strong>{call.stage ? stageName(t, call) : call.model} · </strong>}
      {failureMessage(t, call)}{" "}
      {t(
        "本次已改用本地规则，未自动重试。",
        "Local rules handled this turn. The request was not retried.",
      )}
    </Flag>
  )
}

export function Origin({ reply, leave }: { reply: Answer; leave: () => void }) {
  const { t } = useLang()
  const { workspace } = useApp()
  const call = reply.model_call
  const receipt =
    auditors.includes(workspace.role) &&
    (reply.model_calls ?? (call ? [call] : [])).map(
      (item) =>
        item.id && (
          <Link key={item.id} className="link pf-model-receipt" onClick={leave} to={"/audit/" + item.id}>
            {t("回执", "Receipt")} AI-{item.id}
          </Link>
        ),
    )
  if (reply.mode === "local")
    return (
      <small className="pf-reply-source">
        <HardDrive size={14} />
        <span>
          {reply.proof?.agenda
            ? t("本地查询 · 待处理事项", "Local query · Action center")
            : reply.proof?.definitions?.length
              ? t("系统业务说明", "Business guidance")
              : t("本地规则", "Local rules")}
          {reply.degraded || call
            ? reply.model_calls?.length === 2
              ? t(" · 意图已核对，模型建议不可用", " · Intent verified, advice unavailable")
              : call?.stage &&
                  ["intent", "verification", "authorisation", "response"].includes(call.stage)
                ? t(" · 未采用模型答复", " · Model reply discarded")
                : t(" · 模型未成功返回", " · Model call failed")
            : t(" · 未调用模型", " · No model call")}
        </span>
        {receipt}
      </small>
    )
  if (!call)
    return (
      <small>
        <Cloud size={14} />
        {providerTitle(reply.mode, t)} · {t("历史回复", "Past reply")}
      </small>
    )
  return (
    <small className="pf-reply-source pf-model-origin">
      <Cloud size={14} />
      <span>
        {providerTitle(call.provider, t)} · {call.model}
        {call.scope === "tool_results" &&
          (reply.review_failed
            ? t(" · 首轮说明，回查未完成", " · Initial answer, review unavailable")
            : t(" · 已回查工具依据", " · Reviewed tool evidence"))}
        {call.scope === "question" && t(" · 意图识别，数据本地核算", " · Interpretation, local figures")}
        {call.scope === "fields" && t(" · 字段建议", " · Field suggestion")}
        {call.scope === "plan_counts" &&
          t(" · 工作量建议，本地查待办", " · Workload advice, local worklist")}
        {["guidance", "context", "context_counts"].includes(call.scope) &&
          (reply.proof?.definitions?.length
            ? reply.proof?.rfq
              ? t(" · 理解问题，系统核实定义和数据", " · Interpretation, verified rules and data")
              : t(" · 理解问题，系统提供定义", " · Interpretation, system definitions")
            : reply.proof?.agenda
              ? t(" · 识别意图，本地查待办", " · Interpretation, local worklist")
              : reply.agent?.goals?.some((goal) => goal.cards.length > 0)
                ? t(" · 模型讲解，系统核实入口", " · Model guidance, verified entry points")
                : reply.agent?.steps.length
                  ? t(" · 调用本地工具", " · Local tool read")
                  : t(" · 模型答复", " · Model reply"))}
      </span>
      {receipt}
    </small>
  )
}

export function ToolTrace({ reply }: { reply: Answer }) {
  const { t } = useLang()
  const agent = reply.agent
  if (!agent) return null
  const calls = reply.model_calls || []
  const tools = agent.steps.map((s) => s.title).join(" · ")
  return (
    <>
      {reply.proof?.agenda && agent.supplements?.map((s) => <p key={s.tool}>{s.text}</p>)}
      <details className="pf-tool-trace">
        <summary>
          {t("核对依据", "Check sources")} · {tools || t("对话上下文", "Conversation context")}
        </summary>
        <div>
          <span>
            {agent.now.slice(0, 16).replace("T", " ")} · {agent.weekday} · {agent.zone}
          </span>
          {agent.goals?.flatMap((row, index) =>
            row.cards.map((card) => (
              <span key={index + ":" + card.key}>
                {index + 1} · {card.title} · {card.source || card.route?.[0]} ·{" "}
                {card.revision.slice(0, 8)}
              </span>
            )),
          )}
          {calls.map((call) => (
            <section key={call.id}>
              <strong>
                AI-{call.id} ·{" "}
                {call.scope === "tool_results"
                  ? t("工具说明与可用状态", "Tool descriptions and availability")
                  : call.scope === "plan_counts"
                    ? t("工作量建议", "Workload advice")
                    : call.scope === "context_counts"
                      ? t("本次问题、上下文和本人工作量计数", "Question, context and my workload counts")
                      : t("本次问题和基础上下文", "Question and basic context")}
              </strong>
              <span>
                {call.status === "returned" ? t("校验通过", "Validated") : t("未通过", "Failed")}
                {call.elapsed_ms != null && " · " + (call.elapsed_ms / 1000).toFixed(2) + " s"}
                {call.usage
                  ? " · " + (call.usage.input + call.usage.output) + " tokens"
                  : t(" · 用量未知", " · Usage unknown")}
                {call.estimate
                  ? " · " + t("估算 ", "Est. ") + call.estimate.currency + " " + call.estimate.amount
                  : t(" · 费用未知", " · Cost unknown")}
              </span>
              {call.status === "failed" && (
                <span>
                  {stageName(t, call)} · {failureMessage(t, call)}
                </span>
              )}
            </section>
          ))}
          <span>
            {!calls.length
              ? t("本轮没有向外部模型发送资料。", "No data sent to an external model this turn.")
              : agent.shared_counts
                ? t("仅共享本人工作分类计数，未附加任务原文。", "Counts shared without task text.")
                : t("未附加工作量计数或历史原文。", "No workload counts or raw chat history attached.")}
          </span>
        </div>
      </details>
    </>
  )
}

export function NextReads({
  reply,
  disabled,
  onChoose,
}: {
  reply: Answer
  disabled: boolean
  onChoose: (s: string) => void
}) {
  const { t } = useLang()
  if (!reply.guidance?.options.length) return null
  return (
    <div className="pf-next-reads" role="group" aria-label={t("可继续办理", "Next steps")}>
      {reply.guidance.options.map(({ key, title }, i) => (
        <button type="button" key={key} disabled={disabled} onClick={() => onChoose(title)}>
          <span aria-hidden="true">{i + 1}</span>
          <b>{title}</b>
          <CornerDownRight size={14} aria-hidden="true" />
        </button>
      ))}
    </div>
  )
}
