// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ArrowUpRight, Clock3, UserRoundCheck } from "lucide-react"
import { useLang } from "../api"
import { timestamp } from "../labels"
import { owner, type Summary } from "./data"
import "./badge.css"

export function DutyBadge({ value: d, compact = false }: { value?: Summary; compact?: boolean }) {
  const { t } = useLang()
  if (!d) return null
  const body = (
    <>
      <span>
        <UserRoundCheck size={15} />
        {owner(t, d)}
      </span>
      {d.pending && (
        <span>
          {t("待接手", "Awaiting acceptance")} · {d.pending.name}
        </span>
      )}
      {!compact && d.dispatch_by && (
        <span className={d.late && d.due === d.dispatch_by ? "duty-late" : ""}>
          <Clock3 size={14} />
          {t("分派期限", "Dispatch by")} {timestamp(d.dispatch_by)}
        </span>
      )}
      {!compact && d.due && d.due !== d.dispatch_by && (
        <span className={d.late ? "duty-late" : ""}>
          <Clock3 size={14} />
          {d.late
            ? t("已超时", "Overdue")
            : d.pending?.respond_by === d.due
              ? t("交接回复期限", "Handover reply by")
              : t("最早跟进", "Follow up by")}{" "}
          {timestamp(d.due)}
        </span>
      )}
      {d.to && (
        <strong>
          {d.pending ? t("查看交接", "View handover") : t("责任记录", "History")}{" "}
          <ArrowUpRight size={14} />
        </strong>
      )}
    </>
  )
  return d.to ? (
    <Link className="duty-badge" to={d.to}>
      {body}
    </Link>
  ) : (
    <div className="duty-badge">{body}</div>
  )
}
