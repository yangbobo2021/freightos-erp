// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowLeft, Clock3, RefreshCw, ShieldCheck, UserRound } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { roles } from "../labels"
import { Load } from "../ui"
import type { View } from "./types"
import type { TaskSession } from "./useTask"
import type { useAgentPreferences } from "./preferences"
import "./planning.css"

type Profile = {
  name: string
  office: string
  now: string
  utc_offset?: string
  today: string
  weekday: string
  zone: string
  tools: string[]
  labels: Record<string, string>
  plan?: string
  counts: Record<string, number>
}

export function ContextPanel({
  task,
  preferences,
  remote,
  provider,
  view,
  carry,
  close,
}: {
  task: TaskSession
  preferences: ReturnType<typeof useAgentPreferences>
  remote: boolean
  provider: string
  view: View
  carry: boolean
  close: () => void
}) {
  const { lang, t } = useLang()
  const { workspace: ws } = useApp()
  const current = task.current
  const thread =
    carry && current.state === "active" && current.uid && current.version
      ? "&thread=" + encodeURIComponent(current.uid) + "&version=" + current.version
      : ""
  const response = useQuery<Profile>("assist?lang=" + lang + thread)
  const { data } = response
  const selection = carry ? view.selected?.length || 0 : 0
  const counts = [
    ["late", t("已逾期", "Overdue")],
    ["today", t("今天到期", "Due today")],
    ["three_days", t("未来三天", "Next 3 days")],
  ]
  return (
    <section className="pf-context-details" aria-label={t("本轮上下文", "Turn context")}>
      <div className="pf-context-heading">
        <button className="link" onClick={close}>
          <ArrowLeft size={15} />
          {t("返回对话", "Back to chat")}
        </button>
        <button className="link" disabled={response.loading} onClick={response.retry}>
          <RefreshCw size={13} />
          {t("重新核对", "Recheck")}
        </button>
      </div>
      {!data ? (
        <Load {...response} />
      ) : (
        <>
          <div className="pf-context-person">
            <UserRound size={17} />
            <div>
              <strong>
                {data.name} · {t(...roles[ws.role])}
              </strong>
              <span>{data.office}</span>
            </div>
            <Clock3 size={17} />
            <div>
              <strong>
                {data.today} · {data.weekday} · {data.now.slice(11, 16)}
                {data.utc_offset && " UTC" + data.utc_offset}
              </strong>
              <span>{data.zone}</span>
            </div>
          </div>
          {data.tools.includes("get_my_tasks") && (
            <>
              <div className="pf-context-counts">
                {counts.map(([key, label]) => (
                  <div
                    key={key}
                    className={key === "late" && data.counts[key] ? "pf-has-late" : undefined}
                  >
                    <strong>{data.counts[key]}</strong>
                    <span>{label}</span>
                  </div>
                ))}
              </div>
              <p>
                {t(
                  "未办结共 " +
                    data.counts.open +
                    " 项，其中紧急 " +
                    data.counts.urgent +
                    " 项。未来三天含今天，按到期日计。",
                  data.counts.open +
                    " open items, " +
                    data.counts.urgent +
                    " urgent. The next 3 calendar days include today.",
                )}
              </p>
            </>
          )}
          <h3>{t("接续本轮工作", "Continuing this task")}</h3>
          <p>
            {t(
              "已选 " + selection + " 条记录 · " + Object.keys(view.filters || {}).length + " 项筛选",
              selection + " selected · " + Object.keys(view.filters || {}).length + " filters",
            )}
            {!!current.steps?.length &&
              " · " + t("步骤 ", "Step ") + (current.step || 0) + "/" + current.steps.length}
            {current.draft?.action && " · " + t("有待核对草稿", "Draft for review")}
          </p>
          {data.plan && (
            <div className="pf-context-plan">
              <strong>{t("沿用的计划条件", "Plan carried forward")}</strong>
              <span>{data.plan}</span>
              <small>
                {t("下次查询会重新核对当前记录。", "The next query will check live work again.")}
              </small>
            </div>
          )}
          <label className="pf-context-order">
            {t("新计划默认顺序", "New plan order")}
            <select value={preferences.order} onChange={(e) => preferences.prefer(e.target.value)}>
              <option value="priority">{t("优先级", "Priority")}</option>
              <option value="time">{t("最早到期", "Earliest due")}</option>
            </select>
          </label>
          <details className="pf-context-tools">
            <summary>
              {t("当前岗位可用工具", "Tools for this role")} · {data.tools.length}
            </summary>
            <ul>
              {data.tools.map((name) => (
                <li key={name}>{data.labels[name]}</li>
              ))}
            </ul>
            <p>
              {data.tools.includes("prepare_action")
                ? t(
                    "交接只能准备草稿，变更需预览确认。其余工具只读。",
                    "Handovers are drafts for preview and confirmation. Other tools are read-only.",
                  )
                : t("以上工具只读。", "These tools are read-only.")}
            </p>
          </details>
          <h3>
            <ShieldCheck size={15} />
            {t("资料范围", "Data sharing")}
          </h3>
          {remote ? (
            <>
              <p>
                {t(
                  "普通问答会将本次问题、机构时钟、语言、岗位、可用工具、视图类型、选择数量、工作进度、近期操作类型、计划条件、产品说明和建议标识交给 " +
                    provider +
                    "。",
                  "Chat shares your question, office clock, language, role, tools, view type, selection count, progress, recent tool types, planning conditions, product guidance and suggestion keys with " +
                    provider +
                    ".",
                )}
              </p>
              <p>
                {t(
                  "系统不自动附带姓名、机构名称、历史原文、任务标题、单号或筛选值。请留意自己输入的内容。",
                  "Names, office names, raw chat history, task titles, record numbers and filter values are not attached automatically. Check what you type.",
                )}
              </p>
              <label className="pf-context-permission">
                <input
                  type="checkbox"
                  checked={preferences.reviewing}
                  onChange={(e) => preferences.review(e.target.checked)}
                />
                {t("允许模型回查工具依据", "Allow a second check of tool evidence")}
              </label>
              <p>
                {t(
                  "需要时再发送一次本次问题、工具名称、操作说明、可用状态和比选结论类别（如预计能否按期、成本与时效是否需要取舍）。不会附带业务原文、金额或编号。与工作量建议合计每轮最多两次请求，可能增加费用。此浏览器记住选择。",
                  "When needed, resend this question, tool names, instructions, availability and comparison outcomes (such as projected timeliness and cost vs speed). No record text, amounts or IDs attached. Up to two requests per turn including workload advice. Extra costs may apply. Saved in this browser.",
                )}
              </p>
              <label className="pf-context-permission">
                <input
                  type="checkbox"
                  checked={preferences.sharing}
                  onChange={(e) => preferences.share(e.target.checked)}
                />
                {t("允许模型参考本人工作量统计", "Share my workload counts")}
              </label>
              <p>
                {t(
                  "开启后，问答会附加未完成工作分类计数。安排个人计划时，可再用分类计数生成一次建议，每轮最多两次模型请求。此浏览器记住选择，可随时关闭。",
                  "This adds grouped open work counts. Personal planning may request one extra recommendation using counts only. Up to two model calls per turn. This browser remembers your choice.",
                )}
              </p>
            </>
          ) : (
            <p>
              {t(
                "当前使用本地问答。本次核对和本地提问都不会调用外部模型。",
                "Current mode is local. Neither this check nor local questions call an external model.",
              )}
            </p>
          )}
          <p>
            {t(
              "业务数据以重新核对的结果为准。委托和单证识别、进度通知、比价、机构概览及报表等单独按各自的授权范围处理。",
              "Each read checks current data. Intake, documents, customer updates, rate comparisons, office summaries and reports have separate sharing limits.",
            )}
          </p>
          <button className="btn" onClick={close}>
            {t("完成设置", "Done")}
          </button>
        </>
      )}
    </section>
  )
}
