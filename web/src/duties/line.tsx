// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ChevronRight, Clock3 } from "lucide-react"
import { queryString, useLang } from "../api"
import { stages, type T } from "../labels"
import { modeLabel, nameOf, stageName } from "../movement"
import { type Row, groups, labels, key } from "./data"

function context(r: Row, t: T) {
  const a = r.related
  const stage = () => nameOf(t, stages, String(a.stage))
  if (r.kind === "job")
    return [
      modeLabel(t, { mode: String(a.mode), direction: String(a.direction) }),
      stageName(t, String(a.stage), { mode: String(a.mode), direction: String(a.direction) }) || stage(),
      a.hbl || a.booking,
      a.reference,
    ]
  if (r.kind === "rule")
    return [stage(), t("偏移 " + a.offset_days + " 天", "Offset " + a.offset_days + " days")]
  if (r.kind === "task") return [a.shipment__number, a.priority === "high" ? t("紧急", "Urgent") : null]
  if (r.kind === "sale") return [a.customer__name, a.next_step]
  if (r.kind === "air") return [a.confirmation, a.review ? t("待核实", "Check needed") : null]
  return [a.shipment__number, a.reference, a.through, a.cutoff]
}
function label(r: Row, t: T) {
  if (r.kind === "period") return r.label === "close" ? t("结账", "Close period") : t("重开", "Reopen")
  return r.label
}
export function Trail({ rows }: { rows: Row[] }) {
  const { t } = useLang()
  return (
    <ul className="duty-trail">
      {rows.map((row) => (
        <li key={key(row)}>
          <span>{labels(t)[row.kind]}</span>
          <span>
            <Link className="link" to={row.to}>
              {row.number}
            </Link>{" "}
            {label(row, t)}
          </span>
          <small>
            {row.due || "—"} · v{row.version}
          </small>
        </li>
      ))}
    </ul>
  )
}
export function Line({ row: r, checked, change }: { row: Row; checked: boolean; change: () => void }) {
  const { t } = useLang()
  const route = "/teamwork?" + queryString({ scope: "any", team: r.team, q: r.number })
  const next =
    r.reviewers !== null
      ? r.reviewers
        ? t(r.reviewers + " 人可复核", r.reviewers + " eligible reviewers")
        : t("缺少独立复核人", "No independent reviewer")
      : r.missing
        ? r.requires_change
          ? t("原负责人不能办理下一步", "Owner cannot take next step")
          : t("负责人失效", "Owner ineligible")
        : groups(t)[r.group]
  const detail = context(r, t).filter(Boolean).join(" · ")
  return (
    <li className={"duty-line" + (checked ? " is-picked" : "")}>
      <div>
        {r.group === "direct" && (
          <input
            type="checkbox"
            aria-label={t("交接 ", "Transfer ") + r.number}
            checked={checked}
            onChange={change}
          />
        )}
      </div>
      <div className="duty-text">
        <div>
          <small>{labels(t)[r.kind]}</small>{" "}
          <Link className="link" to={r.to}>
            {r.number}
          </Link>
        </div>
        {r.label && <strong>{label(r, t)}</strong>}
        {detail && <small>{detail}</small>}
      </div>
      <div className="duty-when">
        <small className={r.missing ? "duty-alert" : ""}>{next}</small>
        {r.due && (
          <small className={r.late ? "duty-alert" : ""}>
            <Clock3 size={13} aria-hidden />
            {r.late ? t("逾期 ", "Overdue ") : ""}
            {r.due}
          </small>
        )}
        {r.group === "queue" && (
          <Link className="link" to={route}>
            {t("团队分派", "Assignments")} <ChevronRight size={13} aria-hidden />
          </Link>
        )}
      </div>
    </li>
  )
}
