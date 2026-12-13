// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { CalendarClock, ArrowRight } from "lucide-react"
import { useApp, useLang, useQuery } from "./api"
import { fields, timestamp } from "./labels"
import { Flag, Modal, Status, Spinner, useSubmit } from "./ui"
import { Card, See, Copy } from "./panels"
import type { Consol, Task, Lang } from "./types"
import "./schedule.css"

type Changes = Record<
  string,
  { before: string | null; after: string; days: number | null; manual: boolean }
>
type Impact = {
  id: number
  number: string
  customer: string
  stage: string
  assignee: string
  draft: Record<Lang, string>
  ready: string | null
  deadline: string | null
}
type Effect = {
  booking: null | { id: number; number: string; state: string }
  papers: { id: number; number: string }[]
  reports: number
}
type Preview = {
  affected: Effect
  jobs: Impact[]
  changes: Changes
  replaces: { id: number; number: string }[]
  signature: string
}
type History = {
  affected?: Effect
  id: number
  version: number
  notice: string
  actor: string
  date: string
  changes: Changes
  tasks: { id: number; number: string; shipment: string }[]
}
const dates = ["cutoff", "etd", "eta"] as const

function Related({ effect }: { effect?: Effect }) {
  const { t } = useLang()
  if (!effect || (!effect.booking && !effect.papers.length && !effect.reports)) return null
  return (
    <div className="schedule-related">
      {effect.booking && (
        <p>
          {t("核对海运订舱", "Check the sea booking")} ·{" "}
          <Link to={"/work/ocean-bookings/" + effect.booking.id}>{effect.booking.number}</Link>
        </p>
      )}
      {!!effect.papers.length && (
        <p>
          {t("复查运输单证", "Recheck transport documents")} ·{" "}
          {effect.papers.map((b) => (
            <Link key={b.id} to={"/work/ocean-bills/" + b.id}>
              {b.number}
            </Link>
          ))}
        </p>
      )}
      {!!effect.reports && (
        <p>
          {t("关务复核舱单", "Reports for customs review")} · {effect.reports}
        </p>
      )}
    </div>
  )
}

function Differences({ changes }: { changes: Changes }) {
  const { t } = useLang()
  return (
    <div className="schedule-diff">
      {Object.entries(changes).map(([k, line]) => (
        <div key={k}>
          <div>
            <strong>{t(...fields[k])}</strong>
            <small>{line.manual ? t("人工确认", "Manual") : t("从原文提取", "From notice")}</small>
          </div>
          <div>
            {line.before || "—"}
            <ArrowRight size={13} />
            <strong>{line.after}</strong>
          </div>
          <span className={line.days && line.days > 0 ? "later" : ""}>
            {line.days == null
              ? line.before
                ? t("更换", "Replaced")
                : t("新增", "New")
              : (line.days > 0 ? "+" : "") + line.days + t(" 天", " days")}
          </span>
        </div>
      ))}
    </div>
  )
}

export function MoveSailing({ row }: { row: Consol }) {
  const { t } = useLang()
  const [show, toggle] = useState(false)
  return (
    <>
      <button className="btn" onClick={() => toggle(true)}>
        <CalendarClock size={16} />
        {t(["river", "ocean"].includes(row.mode) ? "船期变更" : "班期变更", "Reschedule")}
      </button>
      {show && <ScheduleForm row={row} close={() => toggle(false)} />}
    </>
  )
}
function ScheduleForm({ row, close }: { row: Consol; close: () => void }) {
  const { api, refresh, notice } = useApp()
  const { t, lang } = useLang()
  const [source, write] = useState("")
  const [manual, setManual] = useState<Record<string, string>>({})
  const [preview, set] = useState<Preview>()
  const [explicit, expand] = useState(false)
  const water = ["river", "ocean"].includes(row.mode) || !!row.sea_booking
  const submit = useSubmit(async (_form, key) => {
    const data = { consol: row.id, notice: source, manual }
    if (!preview) {
      const result = await api<Preview>("schedule/preview", { data, key, version: row.version })
      set(result)
      return
    }
    await api("schedule", { data: { ...data, signature: preview.signature }, key, version: row.version })
    refresh()
    notice(
      t(
        "已更新计划并创建 " + preview.jobs.length + " 项通知任务。",
        "Updated plan and created " + preview.jobs.length + " tasks.",
      ),
    )
    close()
  })
  return (
    <Modal
      title={t(["river", "ocean"].includes(row.mode) ? "船期变更" : "班期变更", "Reschedule")}
      size="large"
      locked={submit.busy}
      close={close}
    >
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <div className="schedule-lane">
            <strong>
              {row.vessel} {row.voyage}
            </strong>
            <span>
              {row.number} · {row.origin} → {row.destination}
            </span>
            {row.mbl && <span>MBL {row.mbl}</span>}
          </div>
          {!preview ? (
            <>
              <label>
                {t("船公司通知或改期依据", "Carrier notice or evidence")}
                <textarea
                  name="notice"
                  value={source}
                  required
                  rows={6}
                  maxLength={5000}
                  placeholder={t(
                    "粘贴通知原文，注明 ETD、ETA 或截关日期，使用完整年月日。",
                    "Paste the notice with labeled ETD, ETA or cut-off dates including the year.",
                  )}
                  onChange={(e) => write(e.target.value)}
                />
              </label>
              <p className="hint">
                {t(
                  water
                    ? "换船时可将“新船名”和“新航次”各写一行，用冒号分隔名称和值。预览不修改业务。"
                    : "在本地提取日期。系统会保留原文，预览期间不会改期或创建任务。",
                  water
                    ? "For replacements use separate lines for New vessel and New voyage. Follow each label with a colon and its value. Preview changes nothing."
                    : "Dates are parsed locally. The notice is retained on confirmation. Preview changes nothing.",
                )}
              </p>
              <div className="schedule-dates">
                {dates.map((k) => (
                  <div key={k}>
                    <small>{t(...fields[k])}</small>
                    <strong>{row[k] || "—"}</strong>
                  </div>
                ))}
              </div>
              <details
                open={explicit}
                onToggle={(e) => expand(e.currentTarget.open)}
                className="schedule-manual"
              >
                <summary>
                  {water
                    ? t("人工核对船名、航次或日期", "Manual vessel, voyage or dates")
                    : t("人工核对日期", "Manual date overrides")}
                </summary>
                <p className="hint">
                  {t(
                    "仅填写要更改的项目，留空则按通知提取或保留原值。",
                    "Enter overrides only. Other values come from the notice or remain unchanged.",
                  )}
                </p>
                {water && (
                  <div className="schedule-dates schedule-names">
                    {(["vessel", "voyage"] as const).map((k) => (
                      <label key={k}>
                        {t(...fields[k])}
                        <input
                          type="text"
                          name={k}
                          maxLength={k === "vessel" ? 100 : 40}
                          placeholder={row[k]}
                          value={manual[k] || ""}
                          onChange={(e) => setManual({ ...manual, [k]: e.target.value })}
                        />
                      </label>
                    ))}
                  </div>
                )}
                <div className="schedule-dates">
                  {dates.map((k) => (
                    <label key={k}>
                      {t(...fields[k])}
                      <input
                        type="date"
                        name={k}
                        value={manual[k] || ""}
                        onChange={(e) => setManual({ ...manual, [k]: e.target.value })}
                      />
                    </label>
                  ))}
                </div>
              </details>
            </>
          ) : (
            <>
              <Differences changes={preview.changes} />
              <Related effect={preview.affected} />
              <details className="schedule-manual">
                <summary>{t("核对改期依据", "View the source notice")}</summary>
                <p className="raw-text">{source}</p>
              </details>
              <h3>
                {t("受影响的单票", "Affected shipments")} · {preview.jobs.length}
              </h3>
              <div className="schedule-impact">
                {preview.jobs.map((job) => (
                  <details key={job.id}>
                    <summary>
                      <strong>{job.number}</strong> {job.customer} <Status value={job.stage} stage />{" "}
                      <span>
                        {t("负责人", "Assignee")} · {job.assignee}
                      </span>
                      {job.ready && (
                        <b className="schedule-risk">
                          {t("备货晚于截点", "Ready after cutoff")} · {job.ready}
                        </b>
                      )}
                      {job.deadline && (
                        <b className="schedule-risk">
                          {t("预计晚于交期", "ETA past deadline")} · {job.deadline}
                        </b>
                      )}
                    </summary>
                    <p className="raw-text">{job.draft[lang]}</p>
                  </details>
                ))}
              </div>
              {preview.replaces.length > 0 && (
                <Flag danger>
                  {t(
                    "下列未完成通知任务将标记为已替代",
                    "The following open tasks will be marked superseded",
                  )}{" "}
                  · {preview.replaces.map((t) => t.number).join("、")}
                </Flag>
              )}
              <Flag>
                {t(
                  "确认后更新计划，并为每票建立一项今天到期的通知任务。展开单票核对草稿，邮件需经办人发送。",
                  "Updates the plan and creates one notification task per shipment due today. Expand a row to review the draft. No email is sent.",
                )}
              </Flag>
            </>
          )}
        </div>
        <footer className="form-footer">
          {submit.error && <Flag danger>{submit.error}</Flag>}
          <div className="actions">
            <button
              type="button"
              className="btn"
              disabled={submit.busy}
              onClick={() => (preview ? set(undefined) : close())}
            >
              {preview ? t("返回核对", "Back") : t("取消", "Cancel")}
            </button>
            <button className="btn primary" type="submit" disabled={submit.busy}>
              {submit.busy && <Spinner />}
              {preview
                ? t("确认改期并创建任务", "Confirm & create tasks")
                : t("预览影响", "Preview impact")}
            </button>
          </div>
        </footer>
      </form>
    </Modal>
  )
}

export function ScheduleHistory({ id }: { id: number }) {
  const { t } = useLang()
  const { data, error } = useQuery<History[]>("schedule?consol=" + id)
  if (error) return <Flag danger>{error}</Flag>
  if (!data?.length) return null
  return (
    <Card title={t("班期变更记录", "Schedule history")}>
      <div className="schedule-log">
        {data.map((log, i) => (
          <details key={log.id} open={i === 0}>
            <summary>
              v{log.version} · {timestamp(log.date)} · {log.actor}
            </summary>
            <div className="stack">
              <Differences changes={log.changes} />
              <Related effect={log.affected} />
              <p className="raw-text">{log.notice}</p>
              <div className="actions">
                {log.tasks.map((task) => (
                  <See kind="tasks" id={task.id} key={task.id}>
                    {task.shipment} · {task.number}
                  </See>
                ))}
              </div>
            </div>
          </details>
        ))}
      </div>
    </Card>
  )
}

export function MessageDraft({ task }: { task: Task }) {
  const { lang, t } = useLang()
  const [chosen, select] = useState<Lang>(lang)
  const languages = (["zh", "en"] as Lang[]).filter((k) => task.customer_draft?.[k])
  if (!languages.length || task.completed_at) return null
  const message = task.customer_draft[chosen] || task.customer_draft[languages[0]]!
  return (
    <Card
      title={
        task.source.startsWith("sailing-")
          ? t("班期通知草稿", "Schedule notification draft")
          : t("客户沟通草稿", "Customer draft")
      }
      actions={<Copy value={message} />}
    >
      <div className="stack">
        <div className="actions">
          {languages.length > 1 &&
            languages.map((k) => (
              <button
                className={"btn tiny " + (chosen === k ? "primary" : "")}
                type="button"
                key={k}
                onClick={() => select(k)}
              >
                {k === "en" ? "English" : "中文"}
              </button>
            ))}
        </div>
        <p className="raw-text">{message}</p>
        <Flag>
          {t(
            "这份草稿尚未发出。请核实最新计划，另行联系客户并记录结果。",
            "Unsent draft. Check the latest plan, contact the customer and record the outcome.",
          )}
        </Flag>
      </div>
    </Card>
  )
}
