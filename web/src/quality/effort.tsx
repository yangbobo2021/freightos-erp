// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { Timer, Plus } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { day, staff, auditors } from "../labels"
import { Card } from "../panels"
import { Flag, Load } from "../ui"
import type { Pair, Proposal } from "../companion/types"
import type { Job } from "../types"
import "./quality.css"

type Row = {
  id: number
  version: number
  worked_on: string
  process: string
  assisted: boolean
  minutes: number
  actor: string
  basis: string
  void_reason: string
  can_void: boolean
}
type Effort = {
  version: number
  scope: string
  minutes: number
  rows: Row[]
  processes: Record<string, Pair>
}
type Check = {
  plan: Proposal
  reason: string
  minutes: number
  process: string
  date: string
  assisted: boolean
}
export function EffortEntries({ job }: { job: Job }) {
  const { api, workspace, notice } = useApp(),
    { t } = useLang()
  const { data, error, retry } = useQuery<Effort>("shipments/" + job.id + "/effort")
  const [mode, change] = useState<"new" | Row>(),
    [pending, set] = useState<Check>(),
    [busy, wait] = useState(false),
    [issue, fail] = useState("")
  const [ref, renew] = useState(() => crypto.randomUUID())
  if (!data) return <Load error={error} retry={retry} />
  const undo = mode !== "new" ? mode : undefined
  async function run(form?: FormData, cancel = false) {
    if (busy) return
    wait(true)
    fail("")
    try {
      if (form) {
        const reason = String(form.get("basis"))
        const minutes = undo?.minutes || Number(form.get("minutes")),
          process = undo?.process || String(form.get("process")),
          date = undo?.worked_on || String(form.get("date")),
          assisted = undo?.assisted ?? form.has("assisted")
        const plan = await api<Proposal>("actions/preview", {
          data: {
            action: undo ? "shipments.void_effort" : "shipments.effort",
            target: job.id,
            version: job.version,
            channel: "human",
            purpose: reason,
            arguments: undo
              ? { entry: undo.id, revision: undo.version, reason }
              : { reference: ref, process, worked_on: date, minutes, assisted, basis: reason },
          },
        })
        set({ plan, reason, minutes, date, process, assisted })
      } else if (pending) {
        await api("actions/" + pending.plan.uid, {
          data: cancel
            ? { cancel: true, reason: t("返回修改工时", "Revise reported minutes") }
            : { confirm: true, fingerprint: pending.plan.fingerprint },
        })
        if (!cancel) {
          notice(undo ? t("工时已作废", "Entry voided") : t("已记录实际投入", "Effort recorded"))
          change(undefined)
          renew(crypto.randomUUID())
          retry()
        }
        set(undefined)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Card
      title={
        <>
          <Timer size={17} /> {t("人工投入", "Human effort")}
        </>
      }
      actions={
        <>
          {auditors.includes(workspace.role) && (
            <Link className="link" to="/quality">
              {t("查看质量与成效", "Quality & outcomes")}
            </Link>
          )}
          {staff.includes(workspace.role) && !mode && (
            <button className="btn tiny" onClick={() => change("new")}>
              <Plus size={14} />
              {t("记录用时", "Log time")}
            </button>
          )}
        </>
      }
    >
      <div className="q-effort">
        <p>
          {data.scope === "all"
            ? t("本票团队合计", "Reported by the team")
            : t("本人填报", "Your entries")}{" "}
          ·{" "}
          <strong>
            {data.minutes ? data.minutes + " " + t("分钟", "min") : t("尚未填报", "Not recorded")}
          </strong>
        </p>
        {issue && <Flag danger>{issue}</Flag>}
        {mode && (
          <form
            key={undo?.id || 0}
            onSubmit={(e) => {
              e.preventDefault()
              void run(new FormData(e.currentTarget))
            }}
          >
            <div className="q-form" hidden={!!pending}>
              {undo ? (
                <p>
                  {t("作废", "Void")} · {undo.actor} · {undo.worked_on} ·{" "}
                  {t(...data.processes[undo.process])} · {undo.minutes} min
                </p>
              ) : (
                <>
                  <label>
                    {t("办理日", "Work date")}
                    <input type="date" name="date" required defaultValue={day()} max={day()} />
                  </label>
                  <label>
                    {t("工作环节", "Process")}
                    <select name="process" defaultValue="documents">
                      {Object.entries(data.processes).map(([key, title]) => (
                        <option key={key} value={key}>
                          {t(...title)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    {t("人工用时（分钟）", "Active minutes")}
                    <input type="number" name="minutes" min={1} max={1440} required />
                  </label>
                  <label className="q-check">
                    <input type="checkbox" name="assisted" />
                    {t("本次使用助手", "Assistant used")}
                  </label>
                </>
              )}
              <label className="q-basis">
                {undo ? t("作废原因", "Reason to void") : t("工作依据", "Basis for time")}
                <input name="basis" required maxLength={240} />
              </label>
              <button className="btn primary" disabled={busy}>
                {t("预览用时", "Preview time")}
              </button>
              <button
                className="btn"
                type="button"
                disabled={busy}
                onClick={() => {
                  change(undefined)
                  fail("")
                }}
              >
                {t("取消", "Cancel")}
              </button>
            </div>
            {pending && (
              <div className="q-line">
                <strong>
                  {job.number} · {pending.date} · {t(...data.processes[pending.process])} ·{" "}
                  {pending.assisted ? t("助手参与", "Assisted") : t("人工办理", "Manual")} ·{" "}
                  {undo ? "−" : "+"}
                  {pending.minutes} min
                </strong>
                <p>{pending.reason}</p>
                <button
                  type="button"
                  className="btn"
                  disabled={busy}
                  onClick={() => run(undefined, true)}
                >
                  {t("返回修改", "Revise")}
                </button>
                <button type="button" className="btn primary" disabled={busy} onClick={() => run()}>
                  {undo ? t("确认作废用时", "Confirm void") : t("确认记录用时", "Confirm time")}
                </button>
              </div>
            )}
          </form>
        )}
        {data.rows.map((row) => (
          <div className="q-line" key={row.id}>
            <time>{row.worked_on}</time>
            <strong>
              {t(...data.processes[row.process])} · {row.minutes} min
            </strong>
            <span>
              {row.actor} · {row.assisted ? t("助手参与", "Assisted") : t("人工办理", "Manual")}
            </span>
            <span>{row.basis}</span>
            {row.void_reason ? (
              <span className="negative">
                {t("已作废", "Voided")} · {row.void_reason}
              </span>
            ) : row.can_void && !mode ? (
              <button className="plain link" onClick={() => change(row)}>
                {t("作废用时", "Void entry")}
              </button>
            ) : null}
          </div>
        ))}
        <small>
          {t(
            "按实际投入填报，不含等待和系统处理时间。更正时先作废原记录。",
            "Enter active work, excluding wait and system time. Void the original before correcting it.",
          )}
        </small>
      </div>
    </Card>
  )
}
