// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ArrowUpRight, CalendarDays, ChevronRight, Clock3, UsersRound } from "lucide-react"
import { Link } from "react-router-dom"
import { useLang } from "../api"

type Counts = { count: number; late?: number; urgent?: number }
export type Plan = {
  order: "time" | "priority"
  team: boolean
  first?: { value: string; deadline: string; reason: string; to: string }
  days: (Counts & { date: string; weekday: string; to: string })[]
  away: string
  affected: number
  affected_to?: string
  handover: { label: string; value: string; to: string; task_number?: string; task_to?: string }[]
  overlaps: { count: number; time: string; to: string }[]
  owners: (Counts & { name: string })[]
  preparing?: boolean
  advice?: {
    origin: "model" | "local"
    reason: string
    focus: { key: string; count: number; text: string }[]
  }
}

export function WorkPlan({
  plan,
  disabled,
  ask,
  leave,
}: {
  plan: Plan
  disabled: boolean
  ask: (text: string) => void
  leave: () => void
}) {
  const { t } = useLang()
  const max = Math.max(1, ...plan.days.map((row) => row.count))
  const [limit, setLimit] = useState(7)
  const [pick, setPick] = useState(false)
  const [day, setDay] = useState(plan.away)
  return (
    <div className="pf-schedule" aria-label={t("工作安排", "Work plan")} role="group">
      {plan.first && (
        <Link className="pf-plan-first" to={plan.first.to} onClick={leave}>
          <span>
            {plan.affected ? t("先核对交接", "Check cover") : t("先核对", "Check first")}
            {plan.first.deadline && <time>{plan.first.deadline}</time>}
          </span>
          <b>{plan.first.value}</b>
          <small>{plan.first.reason}</small>
          <ArrowUpRight size={16} />
        </Link>
      )}
      <div className="pf-schedule-heading">
        <span>
          <CalendarDays size={15} />
          {t("按到期日分布", "Work by due date")}
        </span>
        <span>
          {plan.order === "time" ? t("最早到期", "Earliest due") : t("优先级顺序", "Priority order")}
        </span>
      </div>
      {plan.days.slice(0, limit).map((row) => (
        <Link
          key={row.date}
          to={row.to}
          onClick={leave}
          className={"pf-schedule-day" + (row.date && row.date === plan.away ? " pf-absent" : "")}
        >
          <span>{row.date ? row.date.slice(5) + " · " + row.weekday : t("无时限", "Undated")}</span>
          <i aria-hidden>
            <i style={{ width: (row.count / max) * 100 + "%" }} />
          </i>
          <b>{row.count}</b>
          {row.date && row.date === plan.away ? (
            <em>{t("假设请假", "Away")}</em>
          ) : (
            <ChevronRight size={13} />
          )}
        </Link>
      ))}
      {plan.days.length > limit && (
        <button className="link" onClick={() => setLimit(plan.days.length)}>
          {t("展开全部日期", "Show all dates")}
        </button>
      )}
      {plan.owners.length > 0 && (
        <details className="pf-schedule-owners" open={plan.owners.length < 7}>
          <summary>
            <UsersRound size={14} /> {t("按负责人核对", "Review by owner")}
          </summary>
          {plan.owners.map((r, i) => (
            <div key={i}>
              <span>{r.name}</span>
              <b>{r.count}</b>
              <small>
                {t(
                  "逾期 " + (r.late || 0) + " · 紧急 " + (r.urgent || 0),
                  (r.late || 0) + " late · " + (r.urgent || 0) + " urgent",
                )}
              </small>
            </div>
          ))}
        </details>
      )}
      {plan.overlaps.length > 0 && (
        <details className="pf-schedule-clashes" open={plan.overlaps.length < 4}>
          <summary>
            <Clock3 size={14} /> {t("同一时刻到期", "Coincident deadlines")}
          </summary>
          {plan.overlaps.map((row) => (
            <Link key={row.time} to={row.to} onClick={leave}>
              {row.time.slice(0, 16).replace("T", " ")}
              {row.time.length > 16 && " UTC" + row.time.slice(16)} · {row.count} {t("项", "items")}
              <ArrowUpRight size={13} />
            </Link>
          ))}
        </details>
      )}
      {plan.advice && (
        <section className="pf-schedule-advice" aria-label={t("处理建议", "Recommendations")}>
          <strong>
            {plan.advice.origin === "model"
              ? t("模型建议 · 按工作量统计", "Model advice · counts only")
              : t("本地建议 · 按工作台时限", "Local advice · action center")}
          </strong>
          {plan.advice.focus.map((item, i) => (
            <div key={item.key}>
              <b>{i + 1}</b>
              <span>{item.text}</span>
              <small>
                {item.count} {t("项", "items")}
              </small>
            </div>
          ))}
          {plan.advice.reason && <p>{plan.advice.reason}</p>}
        </section>
      )}
      {plan.affected > 0 && (
        <section className="pf-schedule-cover">
          <strong>
            {t("请假日需要核对", "Review before leave")} · {plan.affected}
          </strong>
          {plan.handover.map((row) => (
            <div key={row.label + row.to}>
              <Link to={row.to} onClick={leave}>
                {row.label} · {row.value} <ArrowUpRight size={13} />
              </Link>
              {row.task_number && /^T\d{7,20}$/i.test(row.task_number) && (
                <button
                  type="button"
                  className="link"
                  disabled={disabled}
                  onClick={() => ask(t("准备交接任务 ", "Prepare handover for task ") + row.task_number)}
                >
                  {t("准备交接草稿", "Prepare handover draft")}
                </button>
              )}
            </div>
          ))}
          {plan.affected_to && (
            <Link className="link" to={plan.affected_to} onClick={leave}>
              {t("查看当天全部事项", "View all work for this day")}
              <ArrowUpRight size={13} />
            </Link>
          )}
        </section>
      )}
      {!plan.team && !disabled && (
        <div className="pf-schedule-try">
          {!pick ? (
            <button type="button" className="link" onClick={() => setPick(true)}>
              {plan.away ? t("换个日期试算", "Try another date") : t("模拟一天请假", "Try a day off")}
            </button>
          ) : (
            <>
              <input
                type="date"
                aria-label={t("假设请假日期", "Assumed day off")}
                value={day}
                onChange={(e) => setDay(e.target.value)}
              />
              <button
                type="button"
                className="link"
                disabled={!day}
                onClick={() => ask(t("如果我 " + day + " 请假呢？", "What if I'm away on " + day + "?"))}
              >
                {t("重新安排", "Replan")}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  )
}
