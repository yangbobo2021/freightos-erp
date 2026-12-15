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
  today: string
  weekday: string
  zone: string
  tools: string[]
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
  const response = useQuery<Profile>("assist?lang=" + lang)
  const { data } = response
  const selection = carry ? view.selected?.length || 0 : 0
  const current = task.current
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
              </strong>
              <span>{data.zone}</span>
            </div>
          </div>
          {data.tools.includes("get_my_tasks") && (
            <>
              <div className="pf-context-counts">
                {counts.map(([key, label]) => (
                  <div key={key}>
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
          <label className="pf-context-order">
            {t("新计划默认顺序", "New plan order")}
            <select value={preferences.order} onChange={(e) => preferences.prefer(e.target.value)}>
              <option value="priority">{t("优先级", "Priority")}</option>
              <option value="time">{t("最早到期", "Earliest due")}</option>
            </select>
          </label>
          <h3>
            <ShieldCheck size={15} />
            {t("资料范围", "Data sharing")}
          </h3>
          {remote ? (
            <>
              <p>
                {t(
                  "普通问答会将本次问题、机构时钟、语言、岗位、可用工具、视图类型、选择数量、工作进度和近期操作类型及计划条件交给 " +
                    provider +
                    "。",
                  "Chat shares your question, office clock, language, role, tools, view type, selection count, progress, recent tool types and planning conditions with " +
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
              "业务数据以每次重新核对的结果为准。外发报表选项、字段短语和单证资料按各自的授权范围处理。",
              "Business facts are checked again on each read. Reports, field matches and document reads keep their own sharing limits.",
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
