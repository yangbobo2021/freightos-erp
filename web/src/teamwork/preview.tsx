// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { ArrowRight, Clock3 } from "lucide-react"
import { useApp, useLang } from "../api"
import { roles, timestamp, type T } from "../labels"
import { categories, directions, modes, type Vocabulary } from "../movement"
import { Flag, FormFooter, Modal, Spinner, useSubmit } from "../ui"
import { exclusions, type Picked, type Suggestion, type Item, type Plan, type Team } from "./data"

export function facts(t: T, types: Vocabulary, item: Item) {
  return [types[item.type], modes[item.mode], directions[item.direction], categories[item.category]]
    .filter(Boolean)
    .map((pair) => t(...pair))
    .join(" · ")
}

export function Evidence({ row, types }: { row: Suggestion; types: Vocabulary }) {
  const { t } = useLang()
  const current = row.case
  const chosen = row.candidates.find((c) => c.member === row.member)
  const { members } = useApp()
  const old = members.find((p) => p.id === current.owner)
  return (
    <div className="team-reason">
      <div>
        <small>
          {current.number}　{facts(t, types, current)}
        </small>
        <b>{current.title}</b>
      </div>
      <div className="team-timing">
        <Clock3 size={14} />
        {timestamp(current.target)}{" "}
        {current.job && (
          <span>
            {" "}
            · {current.job}　{current.customer}
          </span>
        )}
      </div>
      <p>
        {current.owner && (
          <>
            {old?.name || "#" + current.owner} <ArrowRight size={14} />
          </>
        )}
        <strong>{chosen?.name || t("暂无可接成员", "No eligible member")}</strong>
        {chosen && (
          <span>
            {row.manual
              ? t("人工改派", "Adjusted")
              : !row.changed
                ? t("保留原负责人", "Unchanged")
                : t("推荐", "Suggested")}
          </span>
        )}
        {chosen?.at_risk && (
          <span className="team-warn">
            {t("按历史中位数可能超时", "Historical median exceeds remaining time")}
          </span>
        )}
      </p>
      <details>
        <summary>
          {t("比较候选和排除原因", "Candidates and exclusions")} · {row.candidates.length}
        </summary>
        {row.candidates.map((c) => (
          <div className="team-choice" key={c.member}>
            <div>
              <b>{c.name}</b> · {t(...roles[c.role])}
              {c.member === row.preferred && <em>{t("首选", "Top pick")}</em>}
              <small>
                {t("其他在办", "Other open")} {c.open} / {c.capacity}
                {c.job_owner && " · " + t("单票负责人", "Job owner")}
                {c.customer_cases > 0 &&
                  " · " + t("同客户办结", "Same customer") + " " + c.customer_cases}
              </small>
            </div>
            {c.reason ? (
              <span>{t(...exclusions[c.reason])}</span>
            ) : (
              <div className={c.at_risk ? "team-warn" : ""}>
                {c.minutes != null
                  ? t("中位用时 ", "Median ") + c.minutes + t(" 分钟", " min")
                  : t("同类样本不足", "Not enough history")}
                <small>
                  {t("有效同类任务", "Comparable tasks")} · {c.samples}
                </small>
              </div>
            )}
          </div>
        ))}
      </details>
    </div>
  )
}

export function Proposal({
  team,
  types,
  proposal,
  selection,
  close,
  done,
}: {
  team: Team
  types: Vocabulary
  proposal: Plan
  selection: Picked[]
  close: () => void
  done: () => void
}) {
  const { t } = useLang()
  const { api, notice, refresh } = useApp()
  const [data, setData] = useState(proposal)
  const [items, change] = useState(selection)
  const [busy, wait] = useState(false)
  const [error, fail] = useState("")
  const root = "teams/" + team.id
  const submit = useSubmit(async (form, key) => {
    const saved = await api<Plan>(root + "/assign", {
      version: team.version,
      data: { digest: data.digest, items, reason: form.get("reason") || "" },
      key,
    })
    notice(t("已分派 ", "Assigned ") + saved.count + t(" 项任务", " tasks"))
    refresh()
    done()
  })
  async function recalculate(task: number, member: number) {
    if (busy || submit.busy) return
    wait(true)
    fail("")
    const next = items.map((i) => (i.task === task ? { ...i, member: member || undefined } : i))
    try {
      setData(await api<Plan>(root + "/preview", { data: { items: next }, version: team.version }))
      change(next)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Modal
      title={t("核对分派方案", "Review assignments") + " · " + team.name}
      close={close}
      locked={submit.busy || busy}
      size="large"
    >
      <form onSubmit={submit.run}>
        <div className="modal-body stack team-proposal">
          <Flag>
            {t(
              "逐项预占可接数量，优先考虑时限、在办比例及客户经验。近 180 天同类同运输方式已接手并本人办结满 3 项，才显示从分派到办结的用时中位数。",
              "Each choice reserves capacity for this plan. Time risk, workload and customer history affect ranking. Medians use at least three accepted, personally completed tasks of the same type and mode over 180 days.",
            )}
          </Flag>
          {data.results.map((row) => (
            <article key={row.case.id}>
              <Evidence row={row} types={types} />
              {row.member && (
                <label className="team-alternate">
                  {t("本次选择", "Assignment")}
                  <select
                    value={items.find((i) => i.task === row.case.id)?.member || ""}
                    disabled={busy || submit.busy}
                    onChange={(e) => recalculate(row.case.id, Number(e.target.value))}
                  >
                    <option value="">{t("采用系统建议", "Use recommendation")}</option>
                    {row.candidates
                      .filter((c) => !c.reason)
                      .map((c) => (
                        <option key={c.member} value={c.member}>
                          {c.name} · {c.open}/{c.capacity}
                        </option>
                      ))}
                  </select>
                </label>
              )}
            </article>
          ))}
          {data.count !== data.results.length && (
            <Flag>
              {data.results.length - data.count}
              {t(
                " 项维持原状，其他任务可单独确认。",
                " unchanged. Only the remaining assignments will be applied.",
              )}
            </Flag>
          )}
          {error && <Flag danger>{error}</Flag>}
          {busy && <Spinner />}
          {!!data.count && (
            <label>
              {data.manual
                ? t("调整依据（必填）", "Reason for adjustment (required)")
                : t("分派备注（选填）", "Assignment note (optional)")}
              <textarea name="reason" required={data.manual} maxLength={300} rows={2} />
            </label>
          )}
        </div>
        {data.count ? (
          <FormFooter
            busy={submit.busy || busy}
            close={close}
            error={submit.error}
            submit={t("确认分派", "Assign") + " · " + data.count}
          />
        ) : (
          <footer className="form-footer">
            <button className="btn" type="button" onClick={close}>
              {t("返回队列", "Back to queue")}
            </button>
          </footer>
        )}
      </form>
    </Modal>
  )
}

export function QueueLine({
  item,
  types,
  selected,
  toggle,
  now,
}: {
  item: Item
  types: Vocabulary
  selected: boolean
  toggle: () => void
  now: string
}) {
  const { t } = useLang()
  const { members } = useApp()
  const overdue = Date.parse(item.target) < Date.parse(now)
  return (
    <div className={"team-case" + (selected ? " picked" : "")}>
      <input
        type="checkbox"
        aria-label={item.number}
        checked={selected}
        disabled={!item.applicable}
        onChange={toggle}
      />
      <div>
        <Link to={"/tasks/" + item.id}>{item.title}</Link>
        <small>
          {item.number} · {facts(t, types, item)}
          {item.job && " · " + item.job + " " + item.customer}
        </small>
      </div>
      <span>
        {item.owner
          ? members.find((m) => m.id === item.owner)?.name || "#" + item.owner
          : t("待分派", "Unassigned")}
        <small>
          {!item.applicable
            ? t("超出团队范围", "Out of scope")
            : item.priority === "high"
              ? t("紧急", "Urgent")
              : t("普通", "Normal")}
        </small>
      </span>
      <span className={overdue ? "team-warn" : ""}>
        {timestamp(item.target)}
        <small>{overdue ? t("已超时", "Overdue") : t("最迟处理", "Resolve by")}</small>
      </span>
    </div>
  )
}
