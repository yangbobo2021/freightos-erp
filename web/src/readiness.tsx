// SPDX-FileCopyrightText: 2026 yangbobo2021
import {
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  Edit3,
  ListChecks,
  RefreshCw,
  UserRoundPlus,
} from "lucide-react"
import { useState } from "react"
import { Link } from "react-router-dom"
import { useApp, useLang, useQuery } from "./api"
import { day, roles } from "./labels"
import type { Job, Role } from "./types"
import { Load } from "./ui"
import "./readiness.css"

type Blocker = {
  key: string
  label: string
  reason: string
  to: string
  edit: boolean
  task?: number
  checkpoint?: string
}
type Check = {
  state: string
  version: number
  allowed: boolean
  target: string
  stage: string
  ready: boolean
  day: string
  roles: Role[]
  issues: Blocker[]
}

function Issue({ row, job, title, date }: { row: Blocker; job: Job; title: string; date: string }) {
  const { open } = useApp()
  const { t } = useLang()
  function assign() {
    open({
      kind: "tasks",
      stay: true,
      initial: {
        checkpoint: row.checkpoint,
        shipment: job.id,
        title: t("跟进", "Follow up") + " · " + row.label + " · " + job.number,
        notes:
          [job.number, title, date, row.label].join(" · ") +
          "\n" +
          t(
            "请从单票核对下一节点，跟进缺项并登记结果。",
            "Check the next milestone on the shipment, follow up on the missing evidence and record the outcome.",
          ),
        due_on: day(),
        priority: "normal",
      },
    })
  }
  return (
    <li>
      <div>
        <b>{row.label}</b>
        <p>{row.reason}</p>
      </div>
      <div className="actions">
        {row.edit ? (
          <button
            type="button"
            className="plain link"
            onClick={() => open({ kind: "shipments", edit: job, stay: true })}
          >
            <Edit3 size={14} />
            {t("补充单票", "Edit shipment")}
          </button>
        ) : row.to && row.to !== "/shipments/" + job.id ? (
          <Link className="link" to={row.to}>
            {row.to.startsWith("/consols/")
              ? t("查看主单", "Open master")
              : t("查看记录", "View records")}{" "}
            <ArrowUpRight size={14} />
          </Link>
        ) : null}
        {row.task ? (
          <Link className="link" to={"/tasks/" + row.task}>
            <ListChecks size={14} />
            {t("查看交办", "Assigned task")}
          </Link>
        ) : (
          row.checkpoint && (
            <button type="button" className="plain link" onClick={assign}>
              <UserRoundPlus size={14} />
              {t("交办", "Assign")}
            </button>
          )
        )}
      </div>
    </li>
  )
}

export function Readiness({
  job,
  next,
  title,
  record,
  pending,
}: {
  job: Job
  next: string
  title: string
  record: (date: string) => void
  pending?: { to: string; title: string } | null | false
}) {
  const { refresh } = useApp()
  const { t } = useLang()
  const [on, select] = useState(day)
  const info = useQuery<Check>(
    on ? "shipments/" + job.id + "/readiness?on=" + encodeURIComponent(on) : null,
  )
  const data = info.data
  const stale =
    !!data &&
    (job.version !== data.version ||
      data.target !== next ||
      job.stage !== data.stage ||
      data.state !== "active")
  const current = data && !info.loading && !stale && on === data.day
  const clear = current && data.ready
  const roleNames = data?.roles.map((r) => t(...roles[r])).join(" / ")
  return (
    <section className="event-check" aria-label={t("节点预查", "Milestone checks")}>
      <header>
        <b>{title}</b>
        <label>
          {t("核对业务日", "Check date")}
          <input type="date" value={on} max={day()} onChange={(e) => select(e.target.value)} />
        </label>
        <button
          type="button"
          className="plain link"
          disabled={!on || info.loading}
          onClick={stale ? refresh : info.retry}
        >
          <RefreshCw size={14} />
          {stale ? t("刷新业务", "Refresh shipment") : t("重新核对", "Recheck")}
        </button>
      </header>
      {!on ? (
        <p>{t("请选择需要核实的实际日期。", "Select the actual business date.")}</p>
      ) : info.loading || info.error ? (
        <Load error={info.error} retry={info.retry} />
      ) : stale ? (
        <p role="alert">
          {t("单票已变化，请先刷新业务。", "This job has changed. Refresh to continue.")}
        </p>
      ) : (
        data &&
        current && (
          <>
            <div className={"event-result" + (clear ? " clear" : "")} role="status">
              {clear ? <CheckCircle2 size={16} /> : <ListChecks size={16} />}
              <strong>
                {clear
                  ? t("记录通过预查", "Checks passed")
                  : t("待处理环节", "Blocked areas") + " · " + data.issues.length}
              </strong>
              {!data.allowed && (
                <span>
                  {t("可登记岗位", "Recording roles")} · {roleNames}
                </span>
              )}
            </div>
            {!!data.issues.length && (
              <ul>
                {data.issues.map((row) => (
                  <Issue key={row.key} job={job} row={row} title={title} date={data.day} />
                ))}
              </ul>
            )}
            <footer>
              <span>
                {clear
                  ? t(
                      "请核实实际回执。提交时将按登记日期重新核对。",
                      "Verify the actual receipt. Checks repeat on submission for the recorded date.",
                    )
                  : t(
                      "各环节显示第一项限制。交办后仍需补齐实际凭据。",
                      "The first blocker in each area is shown. Assigning a task still requires follow-through on the evidence.",
                    )}
              </span>
              {clear &&
                data.allowed &&
                (pending ? (
                  <Link className="link" to={pending.to}>
                    {pending.title}
                    <ArrowRight size={15} />
                  </Link>
                ) : (
                  <button type="button" className="btn primary small" onClick={() => record(data.day)}>
                    {t("按此日期登记", "Use this date")}
                    <ArrowRight size={15} />
                  </button>
                ))}
            </footer>
          </>
        )
      )}
    </section>
  )
}
