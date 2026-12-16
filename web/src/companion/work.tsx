// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import {
  BookOpen,
  Check,
  ChevronRight,
  ClipboardList,
  CornerDownRight,
  FileCheck,
  FolderOpen,
  Search,
  UserRoundPlus,
} from "lucide-react"
import { useApp, useLang, useQuery, useDebounced } from "../api"
import { roles, staff } from "../labels"
import { Flag, Load } from "../ui"
import { Action } from "./action"
import { Compared, Properties, instant, term } from "./facts"
import {
  identify,
  pagePath,
  same,
  type Observation,
  type Pointer,
  type Scope,
  type Summary,
  type Pair,
  type Turn,
} from "./types"
import { useDesk } from "./view"
import type { TaskSession } from "./useTask"

export const scopeTitle: Record<Scope, Pair> = {
  global: ["全局", "Workspace"],
  view: ["视图", "View"],
  record: ["对象", "Record"],
  task: ["任务", "Task"],
}
const kindTitle: Record<string, Pair> = {
  opened: ["建立任务", "Started"],
  handoff: ["移交", "Handoff"],
  edit: ["人工修改", "Edited"],
  answer: ["对话", "Conversation"],
  preview: ["预览", "Preview"],
  executed: ["已执行", "Executed"],
  withdrawn: ["已撤回", "Withdrawn"],
  cancelled: ["已取消", "Cancelled"],
}
type Go = (uid: string) => void
type See = (ref: Pointer) => void
export function History({ resume }: { resume: Go }) {
  const { t, lang } = useLang(),
    { workspace } = useApp()
  const { view } = useDesk()
  const [query, type] = useState(""),
    [page, set] = useState(1),
    [state, select] = useState("active"),
    [related, filter] = useState(false)
  const ref = view.selected?.length === 1 ? view.selected[0] : undefined
  const params = new URLSearchParams({ q: useDebounced(query), page: String(page), state })
  if (related && ref) {
    params.set("kind", ref.kind)
    params.set("target", String(ref.id))
  }
  const { data, error, retry } = useQuery<{ results: Summary[]; more: boolean }>("threads?" + params)
  return (
    <div className="pf-history">
      <div className="pf-toolbar">
        <label className="pf-find">
          <Search size={16} />
          <input
            type="search"
            aria-label={t("搜索对话", "Search conversations")}
            placeholder={t("搜索对话或任务", "Search conversations or tasks")}
            value={query}
            onChange={(e) => {
              type(e.target.value)
              set(1)
            }}
          />
        </label>
        <select
          aria-label={t("任务状态", "Task status")}
          value={state}
          onChange={(e) => {
            select(e.target.value)
            set(1)
          }}
        >
          <option value="active">{t("办理中", "Active")}</option>
          <option value="done">{t("已结束", "Done")}</option>
          <option value="">{t("全部", "All")}</option>
        </select>
      </div>
      {ref && (
        <label className="pf-check">
          <input
            type="checkbox"
            checked={related}
            onChange={(e) => {
              filter(e.target.checked)
              set(1)
            }}
          />
          {t("仅与本记录有关", "Only this record")} · {t(...term(ref.kind))} #{ref.id}
        </label>
      )}
      {!data ? (
        <Load error={error} retry={retry} />
      ) : (
        <>
          {!data.results.length && (
            <p className="muted">{t("当前没有匹配的对话。", "No matching conversations.")}</p>
          )}
          {data.results.map((r) => (
            <button className="pf-row" key={r.uid} onClick={() => resume(r.uid)}>
              <span>
                <strong>{r.title}</strong>
                <small>
                  {t(...scopeTitle[r.scope])} · {instant(r.updated_at, workspace.time_zone, lang)}
                  {r.count ? " · " + r.step + "/" + r.count : ""}
                </small>
              </span>
              <ChevronRight size={16} />
            </button>
          ))}
          {(page > 1 || data.more) && (
            <div className="actions">
              <button className="btn" disabled={page === 1} onClick={() => set(page - 1)}>
                {t("上一页", "Previous")}
              </button>
              <button className="btn" disabled={!data.more} onClick={() => set(page + 1)}>
                {t("下一页", "Next")}
              </button>
            </div>
          )}
        </>
      )}
    </div>
  )
}

function Handoff({ task, refs }: { task: TaskSession; refs: Observation[] }) {
  const { t } = useLang()
  const { members, user } = useApp()
  const [recipient, choose] = useState("")
  const [note, type] = useState("")
  const [selected, select] = useState<Pointer[]>([])
  const candidates = members.filter(
    (m) => m.active && m.version && m.user !== user.id && staff.includes(m.role),
  )
  const to = candidates.find((m) => String(m.id) === recipient)
  if (!candidates.length) return null
  return (
    <details className="pf-handoff">
      <summary>
        <UserRoundPlus size={15} /> {t("移交办理", "Transfer work")}
      </summary>
      <form
        className="pf-action"
        onSubmit={(e) => {
          e.preventDefault()
          if (to?.version) void task.transfer(to.id, to.role, to.version, note, selected).catch(() => {})
        }}
      >
        <Flag>
          {t(
            "只移交下面的说明和勾选的业务。原对话、草稿与确认权不会转交。移交后你将无法继续打开此任务。",
            "Only this note and checked records will be shared. Conversation history, drafts and approvals stay private. You will lose access to this task.",
          )}
        </Flag>
        <label>
          {t("接收同事", "Recipient")}
          <select value={recipient} onChange={(e) => choose(e.target.value)} required>
            <option value="">{t("选择接收人", "Select a colleague")}</option>
            {candidates.map((m) => (
              <option value={m.id} key={m.id}>
                {m.name} · {t(...roles[m.role])}
              </option>
            ))}
          </select>
        </label>
        {refs.map((v) => (
          <label className="pf-check" key={v.kind + v.id}>
            <input
              type="checkbox"
              checked={selected.some((r) => same(r, v))}
              onChange={(e) =>
                select(
                  e.target.checked
                    ? [...selected, { kind: v.kind, id: v.id }]
                    : selected.filter((r) => !same(r, v)),
                )
              }
            />
            {identify(v.current, v)}
          </label>
        ))}
        <label>
          {t("交接说明", "Handoff note")}
          <textarea
            rows={3}
            maxLength={600}
            required
            value={note}
            onChange={(e) => type(e.target.value)}
          />
        </label>
        <button className="btn" disabled={task.saving || !to || !note.trim()}>
          {t("确认移交", "Confirm transfer")}
        </button>
      </form>
    </details>
  )
}
function TurnSummary({ turn, see }: { turn: Turn; see: See }) {
  const { t, lang } = useLang(),
    { workspace } = useApp()
  const answer = turn.answer
  return (
    <details>
      <summary>
        #{turn.sequence} · {kindTitle[turn.kind] ? t(...kindTitle[turn.kind]) : turn.kind} ·{" "}
        {instant(turn.at, workspace.time_zone, lang)}
      </summary>
      {turn.restricted ? (
        <Flag>{t("当前权限不足", "Access is now restricted")}</Flag>
      ) : (
        <>
          <small>
            {turn.actor} · {turn.role}
          </small>
          {turn.instruction && <p>{turn.instruction}</p>}
          {answer?.answer && <p>{answer.answer}</p>}
          {turn.snapshot?.draft && Object.keys(turn.snapshot.draft).length > 0 && (
            <Properties items={turn.snapshot.draft} />
          )}
          {turn.references?.map((v) => (
            <button key={v.kind + v.id} className="pf-row" onClick={() => see(v)}>
              <FileCheck size={14} />
              {identify(v.then, v)} · v{v.version}
              <ChevronRight size={14} />
            </button>
          ))}
          {turn.operation && (
            <small>
              {t("关联操作", "Operation")} <code>{turn.operation}</code>
            </small>
          )}
        </>
      )}
    </details>
  )
}
export function Work({ task, see }: { task: TaskSession; see: See }) {
  const { t } = useLang(),
    { workspace } = useApp()
  const { view } = useDesk()
  const { thread, current, save, edit } = task
  const [proposed, add] = useState("")
  const steps = current.steps || [],
    step = current.step || 0
  const active = current.state !== "done"
  const refs: Observation[] = []
  for (const record of [
    ...(thread?.references || []),
    ...(thread?.turns.flatMap((r) => r.references || []) || []).reverse(),
  ]) {
    if (!refs.some((ref) => same(ref, record))) refs.push(record)
  }
  const finish = thread?.turns.at(-1)
  return (
    <div className="pf-work">
      {finish?.kind === "executed" && (
        <Flag>
          {t(
            "已执行，可在下方核对关联操作及业务结果。",
            "Completed. See the operation and result below.",
          )}
        </Flag>
      )}
      {thread?.references
        .filter((r) => r.changed)
        .map((r) => (
          <Compared record={r} key={r.kind + r.id} />
        ))}
      <section>
        <div className="pf-toolbar">
          <input
            aria-label={t("任务名称", "Task name")}
            placeholder={t("为这项工作命名", "Name this task")}
            value={current.title || ""}
            maxLength={160}
            disabled={!active}
            onChange={(e) => edit({ title: e.target.value })}
          />
          <select
            aria-label={t("对话范围", "Scope")}
            value={current.scope || "task"}
            disabled={!active}
            onChange={(e) => edit({ scope: e.target.value as Scope })}
          >
            {(Object.keys(scopeTitle) as Scope[]).map((scope) => (
              <option key={scope} value={scope} disabled={scope === "record" && !view.selected?.length}>
                {t(...scopeTitle[scope])}
              </option>
            ))}
          </select>
        </div>
        {active && (
          <label>
            {t("工作笔记", "Working notes")}
            <textarea
              className="pf-working-note"
              value={current.draft?.note || ""}
              rows={2}
              placeholder={t("记下待核实的内容", "What needs checking?")}
              maxLength={12000}
              onChange={(e) => task.amend({ note: e.target.value })}
            />
          </label>
        )}
        {!active && current.draft?.note && <p>{current.draft.note}</p>}
        <div className="section-header">
          <h4>
            <ClipboardList size={16} /> {t("办理步骤", "Plan")} · {step}/{steps.length}
          </h4>
          {!steps.length && active && (
            <button
              className="plain link"
              onClick={() =>
                edit({
                  steps: [
                    t("核对来源与差异", "Check sources and conflicts"),
                    t("准备操作并复核影响", "Prepare and review impact"),
                    t("确认结果与交接", "Verify result and hand off"),
                  ],
                  step: 0,
                  scope: "task",
                })
              }
            >
              {t("生成核对步骤", "Add review steps")}
            </button>
          )}
        </div>
        <ol className="pf-steps">
          {steps.map((text, i) => (
            <li key={i} aria-current={i === step ? "step" : undefined}>
              <button
                disabled={!active || task.saving}
                onClick={() => void save({ step: i < step ? i : i + 1 }).catch(() => {})}
              >
                <span>{i < step ? <Check size={13} /> : i + 1}</span>
                {text}
              </button>
            </li>
          ))}
        </ol>
        {active && steps.length < 30 && (
          <form
            className="pf-toolbar"
            onSubmit={(e) => {
              e.preventDefault()
              if (proposed.trim()) {
                edit({ steps: [...steps, proposed.trim()], scope: "task" })
                add("")
              }
            }}
          >
            <input
              value={proposed}
              aria-label={t("新步骤", "New step")}
              maxLength={160}
              onChange={(e) => add(e.target.value)}
              placeholder={t("增加一个步骤", "Add a step")}
            />
            <button className="btn" disabled={!proposed.trim()}>
              {t("添加", "Add")}
            </button>
          </form>
        )}
        {active && (
          <button
            className="btn"
            disabled={task.saving}
            onClick={() => void save({ scope: current.scope || "task" }).catch(() => {})}
          >
            {t("保存进度", "Save progress")}
          </button>
        )}
      </section>
      <section>
        <h4>
          <CornerDownRight size={15} />
          {t("当前业务", "Current work")}
        </h4>
        {view.selected?.map((ref) => (
          <button className="pf-row" key={ref.kind + ref.id} onClick={() => see(ref)}>
            {t(...term(ref.kind))} #{ref.id} · {t("核对凭据", "Check evidence")}{" "}
            <ChevronRight size={14} />
          </button>
        ))}
        {!view.selected?.length && (
          <small>
            {t(
              "在业务列表勾选记录或打开详情，即可在这里核对。",
              "Choose a row or open its details to review it here.",
            )}
          </small>
        )}
        <Action task={task} />
      </section>
      {thread && (
        <>
          {refs.length > 0 && (
            <section>
              <h4>
                <FolderOpen size={15} />
                {t("关联业务", "References")}
              </h4>
              {refs.map((record) => {
                const link = pagePath(record)
                return (
                  <div className="pf-reference" key={record.kind + record.id}>
                    <button className="plain link" onClick={() => see(record)}>
                      {identify(record.current, record)} · v{record.version}
                    </button>
                    {link && <Link to={link}>{t("打开", "Open")} ↗</Link>}
                  </div>
                )
              })}
            </section>
          )}
          <section>
            <h4>
              <BookOpen size={15} />
              {t("办理记录", "Activity")}
            </h4>
            {[...thread.turns].reverse().map((turn) => (
              <TurnSummary turn={turn} key={turn.sequence} see={see} />
            ))}
            {thread.more && (
              <button
                className="plain link"
                onClick={() => void task.more().catch((e) => task.fail(e.message))}
              >
                {t("更早记录", "Earlier activity")}
              </button>
            )}
          </section>
          <section>
            {active && staff.includes(workspace.role) && (
              <Handoff key={thread.uid} task={task} refs={refs} />
            )}
            <button
              className="btn"
              disabled={task.saving || !!thread.proposal}
              onClick={() => void save({ state: active ? "done" : "active" }).catch(() => {})}
            >
              {active ? t("结束本次工作", "Finish this work") : t("继续办理", "Reopen work")}
            </button>
          </section>
        </>
      )}
    </div>
  )
}
