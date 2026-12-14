// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight, ChartNoAxesCombined } from "lucide-react"
import { Link } from "react-router-dom"
import { queryString, useLang } from "../api"
import type { ReportOrigin } from "../decisions"
import type { T } from "../labels"
import { interval, picks, text, useTitles } from "./data"

export function signals(t: T): Record<string, string> {
  return {
    missing_dep: t("离港待核实", "Departure unverified"),
    missing_arr: t("到港待核实", "Arrival unverified"),
    awaiting: t("已到达待签收", "Awaiting delivery"),
    pending_plan: t("计划待确认", "Plan unconfirmed"),
    no_plan: t("未关联集运", "No consolidation"),
    missing_kg: t("缺毛重", "Missing weight"),
    missing_pieces: t("缺件数", "Missing pieces"),
    missing_cbm: t("缺体积", "Missing volume"),
  }
}

export function basis(t: T, value: Pick<ReportOrigin, "flags" | "reference" | "age">) {
  const { flags, reference, age } = value
  if (!reference || age === null) return ""
  const name =
    flags[0] === "awaiting" ? t("已到达", "Arrived") : flags[0] === "missing_dep" ? "ETD" : "ETA"
  return (
    name +
    " " +
    reference +
    " · " +
    (age === 0 ? t("当日", "Same day") : t(`已过 ${age} 天`, `${age}d elapsed`))
  )
}

export function ReviewOrigin({ value: v }: { value: ReportOrigin }) {
  const { t } = useLang(),
    title = useTitles()
  const s = v.scope
  return (
    <div className="review-origin">
      <b>
        <ChartNoAxesCombined size={16} />
        {text(t, v.labels.report)} · {text(t, v.labels.metric)}
      </b>
      <span>
        {[
          text(t, v.labels.day),
          interval(s.from_on, s.through),
          s.segment && title(s.group, v.segment),
          s.slice && t("分段起日 ", "Period starting ") + s.slice,
          picks(t)[s.include],
        ]
          .filter(Boolean)
          .join(" · ")}
      </span>
      <span>
        {v.flags.map((f) => signals(t)[f]).join(" / ")} {basis(t, v)}
      </span>
      <small>
        {t(
          `核对时选中 ${v.selected} 票，需核实 ${v.count} 票。本票归属日 ${v.report_day}。`,
          `${v.count} of ${v.selected} jobs flagged at review. Report date for this job ${v.report_day}.`,
        )}{" "}
        · {v.today} ({v.time_zone})
      </small>
      <Link className="link" to={"/performance?" + queryString(s)}>
        {t("用原筛选复查当前报表", "Reopen current figures with original filters")}{" "}
        <ArrowUpRight size={14} />
      </Link>
    </div>
  )
}
