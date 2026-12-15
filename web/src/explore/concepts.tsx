// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLayoutEffect, useRef, useState, type ReactNode } from "react"
import { Link } from "react-router-dom"
import {
  BookOpenCheck,
  ArrowUpRight,
  ChevronDown,
  History,
  ListPlus,
  Check,
  X,
  Lock,
} from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { day, roles, staff, commercial, leads, timestamp } from "../labels"
import { useDesk } from "../companion/view"
import type { Proposal, View, Facts } from "../companion/types"
import type { Role } from "../types"
import { Flag, Load } from "../ui"
import { Chips, type Tools } from "./filters"
import { useText, type Answer, type Term, type Row } from "./data"
import "./concepts.css"

type Entry = Term & {
  view: View
  roles: Role[]
  team: number | null
  team_name: string | null
  editor: string
  updated_at: string
}
type Directory = {
  results: Entry[]
  publish: boolean
  teams: { id: number; name: string }[]
  roles: Role[]
}
type Version = { ordinal: number; actor: string; at: string }
type Archive = { versions: Version[]; more: boolean; selected: { after: Entry; reason: string } }
type Params = {
  action: string
  arguments: Facts
  purpose: string
  target?: number
  version?: number
  channel: "human" | "workflow"
}
type Candidate = { params: Params; plan: Proposal }

function useConfirm(
  done: (p: Candidate, result: { number?: string; id: number; version: number }) => void,
) {
  const { api } = useApp(),
    { t } = useLang()
  const [active, set] = useState<Candidate>()
  const [busy, wait] = useState(false),
    [error, fail] = useState("")
  async function run(data: Params | "confirm" | "back") {
    if (busy) return
    wait(true)
    fail("")
    try {
      if (typeof data === "object") {
        const plan = await api<Proposal>("actions/preview", { data })
        set({ params: data, plan })
      } else if (active) {
        const { plan } = active
        const reply = await api<{ result: { number?: string; id: number; version: number } }>(
          "actions/" + plan.uid,
          {
            data:
              data === "confirm"
                ? { confirm: true, fingerprint: plan.fingerprint }
                : { cancel: true, reason: t("返回调整", "Revise before submission") },
          },
        )
        set(undefined)
        if (data === "confirm") done(active, reply.result)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return { run, busy, active, error }
}

function Confirm({
  label,
  session,
  stale,
  children,
}: {
  stale?: boolean
  label: string
  session: ReturnType<typeof useConfirm>
  children: ReactNode
}) {
  const { t } = useLang()
  const { active, busy, run, error } = session
  const preview = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (active) preview.current?.scrollIntoView({ block: "center" })
  }, [active])
  return (
    <>
      {error && <Flag danger>{error}</Flag>}
      {active && (
        <div className="ex-confirm" ref={preview}>
          {stale && (
            <Flag danger>
              {t("当前视图已变化，请返回重新预览。", "View changed. Go back and preview again.")}
            </Flag>
          )}
          {children}
          <div className="ex-line">
            <button
              type="button"
              className="btn primary"
              disabled={busy || stale}
              onClick={() => run("confirm")}
            >
              <Check size={14} />
              {label}
            </button>
            <button type="button" className="btn" disabled={busy} onClick={() => run("back")}>
              {t("返回调整", "Revise")}
            </button>
            <small>
              {t("预览有效至 ", "Preview expires ")}
              {timestamp(active.plan.expires_at)}
            </small>
          </div>
        </div>
      )}
    </>
  )
}

function Conditions({ entry, tools }: { entry: View; tools: Tools }) {
  const { t, label, metric } = useText(tools.fields)
  const d = entry.definition
  const signs: Record<string, string> = {
    add: "+",
    subtract: "−",
    multiply: "×",
    ratio: "÷",
    change_pct: t("相对变化", "change vs"),
  }
  return (
    <div className="ex-fixed">
      <div inert>
        <Chips {...tools} view={entry} />
      </div>
      {d?.calculations?.map((m) => (
        <span key={m.key}>
          {m.title} = {label(m.left)} {signs[m.op]} {label(m.right)}
          {m.op === "ratio" ? " × 100%" : ""}
        </span>
      ))}
      {d?.metrics?.length ? (
        <span>
          {t("指标 ", "Measures ")}
          {d.metrics.map(metric).join(" · ")}
        </span>
      ) : null}
    </div>
  )
}

function Versions({ entry, tools }: { entry: Entry; tools: Tools }) {
  const { t } = useLang()
  const [at, select] = useState(""),
    [page, show] = useState(1)
  const { data, error, retry } = useQuery<Archive>(
    "evidence/concepts/" + entry.id + "?page=" + page + (at ? "&at=" + at : ""),
  )
  if (!data) return <Load error={error} retry={retry} />
  const record = data.selected?.after
  return (
    <div className="ex-versions">
      <div className="ex-line">
        {data.versions.map((v) => (
          <button
            className="btn tiny"
            key={v.ordinal}
            aria-pressed={v.ordinal === Number(at || entry.version)}
            onClick={() => select(String(v.ordinal))}
          >
            v{v.ordinal} · {v.actor} · {timestamp(v.at)}
          </button>
        ))}
        {page > 1 && (
          <button className="plain link" onClick={() => show(page - 1)}>
            {t("更新", "Newer")}
          </button>
        )}
        {data.more && (
          <button className="plain link" onClick={() => show(page + 1)}>
            {t("更早", "Older")}
          </button>
        )}
      </div>
      {record && (
        <>
          <strong>
            {record.title} · v{record.version}
          </strong>{" "}
          {record.summary}
          <Conditions tools={tools} entry={record.parameters} />
          <small>
            {t("变更原因 ", "Reason ")}
            {data.selected.reason || "—"}
          </small>
        </>
      )}
    </div>
  )
}

type Mode = { intent: "publish" | "retire" | "history"; entry?: Entry }
function Publish({
  tools,
  answer,
  menu,
  list,
  exit,
  applied,
}: {
  tools: Tools
  answer?: Answer
  menu: Mode
  list: Directory
  exit: () => void
  applied: (view: View) => void
}) {
  const { t } = useLang(),
    { workspace, notice } = useApp()
  const { entry } = menu,
    retire = menu.intent === "retire"
  const session = useConfirm((chosen, result) => {
    notice(retire ? t("口径已停用", "Definition retired") : t("企业口径已发布", "Definition published"))
    const raw = chosen.params.arguments.view as View | undefined
    const { kind, columns, group, sort, layout, definition } = raw || {}
    applied(
      retire
        ? { kind: tools.subject.key }
        : {
            kind,
            columns,
            group,
            sort,
            layout,
            definition: {
              chart: definition?.chart,
              mark: definition?.mark,
              concept: { id: result.id, version: result.version },
            },
          },
    )
  })
  const { active, busy } = session
  function submit(f: FormData) {
    if (!answer && !retire) return
    const purpose = String(f.get("purpose"))
    const params = retire
      ? { reason: purpose }
      : {
          title: String(f.get("title")),
          summary: String(f.get("summary")),
          roles: f.getAll("roles").map(String),
          team: Number(f.get("team")) || null,
          view: { ...answer!.view, library: tools.view.library },
          digest: answer!.digest,
        }
    void session.run({
      action: retire ? "concepts.retire" : entry ? "concepts.publish" : "concepts.create",
      target: entry?.id,
      version: entry?.version,
      purpose,
      channel: "human",
      arguments: params,
    })
  }
  const preview = active?.params.arguments
  const impact = active?.plan.impact.find((x) => x.kind === "concepts")
  const counts = impact?.changes.counts?.[1] as Answer["counts"] | undefined
  return (
    <>
      <form
        hidden={!!active}
        onSubmit={(e) => {
          e.preventDefault()
          submit(new FormData(e.currentTarget))
        }}
      >
        <div className="ex-line">
          <strong>
            {retire
              ? t("停用企业口径", "Retire definition")
              : entry
                ? t("修订企业口径", "Revise definition")
                : t("发布当前口径", "Publish current criteria")}
          </strong>
          {entry && (
            <span>
              {entry.title} · v{entry.version}
            </span>
          )}
          <button
            type="button"
            className="icon ex-end"
            disabled={busy}
            onClick={exit}
            aria-label={t("取消编辑", "Cancel editing")}
          >
            <X size={15} />
          </button>
        </div>
        {!retire && (
          <>
            <p>
              {t(
                "下方实时视图中的条件、计算列和指标会随口径发布。可先调整，再预览。",
                "The live criteria, calculated columns and metrics below will form the definition. Adjust them before previewing.",
              )}
            </p>
            <div className="ex-form">
              <label>
                {t("口径名称", "Definition name")}
                <input name="title" required minLength={2} maxLength={80} defaultValue={entry?.title} />
              </label>
              <label className="ex-wide">
                {t("业务含义", "Business meaning")}
                <input name="summary" required maxLength={320} defaultValue={entry?.summary} />
              </label>
              <label>
                {t("适用团队", "Team")}
                <select name="team" defaultValue={entry?.team ?? ""}>
                  <option value="">{t("本机构", "Office")}</option>
                  {list.teams.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <details open={!!entry?.roles.length}>
              <summary>
                {t("限定使用岗位", "Limit to roles")} ·{" "}
                {t(
                  "不勾选时按原有数据权限开放，主管保留管理权。",
                  "Leave empty to use existing permissions. Leads retain management access.",
                )}
              </summary>
              <div className="ex-checks">
                {list.roles
                  .filter((k) => workspace.roles.includes(k) && !leads.includes(k))
                  .map((k) => (
                    <label key={k}>
                      <input
                        type="checkbox"
                        name="roles"
                        value={k}
                        defaultChecked={entry?.roles.includes(k)}
                      />
                      {t(...roles[k])}
                    </label>
                  ))}
              </div>
            </details>
          </>
        )}
        <div className="ex-form">
          <label className="ex-wide">
            {t("变更原因", "Reason for change")}
            <input name="purpose" required maxLength={300} />
          </label>
          <button
            className="btn primary"
            disabled={busy || (!retire && (!answer || !!answer.basis.at || !!answer.basis.concept))}
          >
            {t("预览口径", "Preview definition")}
          </button>
        </div>
      </form>
      <Confirm
        label={retire ? t("确认停用", "Confirm retirement") : t("确认发布", "Confirm publication")}
        session={session}
        stale={!retire && !!preview && preview.digest !== answer?.digest}
      >
        {active && preview && (
          <>
            <strong>
              {retire ? entry?.title : String(preview.title)} · v{(entry?.version || 0) + 1}
            </strong>
            {entry && (
              <p>
                {t(
                  "原版本引用将停止使用，已保存的查询和待执行操作需重新核对。",
                  "References to the prior version will stop working. Review saved queries and pending actions again.",
                )}
              </p>
            )}
            {entry && !retire && (
              <details>
                <summary>
                  {t("变更前", "Previous")} · v{entry.version} · {entry.summary}
                </summary>
                <Conditions tools={tools} entry={entry.parameters} />
              </details>
            )}
            {!retire && (
              <>
                <p>{String(preview.summary)}</p>
                <Conditions entry={preview.view as View} tools={tools} />
                <span>
                  {list.teams.find((x) => x.id === preview.team)?.name || workspace.name} ·{" "}
                  {(preview.roles as Role[]).map((k) => t(...roles[k])).join(" / ") ||
                    t("按原数据权限", "Existing permissions")}
                </span>
                {counts && (
                  <div>
                    {t("全量 ", "Scope ")}
                    {counts.population} · {t("命中 ", "Matches ")}
                    {counts.matched} · {t("缺证 ", "Missing ")}
                    {counts.missing}
                  </div>
                )}
              </>
            )}
            <small>
              {t("变更原因 ", "Reason ")}
              {active.params.purpose}
            </small>
          </>
        )}
      </Confirm>
    </>
  )
}

function Assign({ answer, row, done }: { answer: Answer; row: Row; done: () => void }) {
  const { t } = useLang(),
    { members, notice, user } = useApp()
  const session = useConfirm((_, result) => {
    notice(t("已创建任务 ", "Task created ") + result.number)
    done()
  })
  const selected = session.active?.params.arguments
  const { label, show } = useText(answer.fields)
  const options = members.filter((m) => m.active && staff.includes(m.role))
  return (
    <div className="ex-assign">
      <form
        className="ex-form"
        hidden={!!session.active}
        onSubmit={(e) => {
          e.preventDefault()
          const f = new FormData(e.currentTarget)
          void session.run({
            action: "tasks.create",
            purpose: String(f.get("notes")),
            channel: "workflow",
            arguments: {
              title: f.get("title"),
              notes: f.get("notes"),
              owner: Number(f.get("owner")),
              due_on: f.get("due_on"),
              priority: f.get("priority"),
              shipment: row.id,
              concept: { view: answer.view, digest: answer.digest },
            },
          })
        }}
      >
        <strong>{row.number}</strong>
        <label>
          {t("任务标题", "Task title")}
          <input
            name="title"
            defaultValue={t("复核单票经营条件", "Review shipment terms")}
            maxLength={150}
            required
          />
        </label>
        <label>
          {t("负责人", "Owner")}
          <select name="owner" defaultValue={options.find((m) => m.user === user.id)?.id} required>
            {options.map((x) => (
              <option value={x.id} key={x.id}>
                {x.name || x.username} · {t(...roles[x.role])}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("截止日", "Due date")}
          <input name="due_on" type="date" required defaultValue={day(1)} />
        </label>
        <label>
          {t("优先级", "Priority")}
          <select name="priority">
            <option value="normal">{t("普通", "Normal")}</option>
            <option value="high">{t("紧急", "High")}</option>
          </select>
        </label>
        <label className="ex-wide">
          {t("交办说明", "Instruction")}
          <input name="notes" maxLength={600} required />
        </label>
        <button className="btn" disabled={session.busy}>
          {t("预览任务", "Preview task")}
        </button>
        <small>
          {t(
            "普通任务可由团队查看。请只填写可以共享的说明，系统不会复制财务数据。",
            "Team members can see task text. Enter shareable instructions only. Financial values are not copied.",
          )}
        </small>
      </form>
      <Confirm label={t("确认交办", "Confirm assignment")} session={session}>
        {selected && (
          <>
            <strong>
              {row.number} · {String(selected.title)}
            </strong>
            <span>
              {options.find((m) => m.id === selected.owner)?.name} · {String(selected.due_on)} ·{" "}
              {selected.priority === "high" ? t("紧急", "High") : t("普通", "Normal")}
            </span>
            <p>{String(selected.notes)}</p>
            <div className="ex-fixed">
              <span>
                {answer.basis.concept?.title} · v{answer.basis.concept?.version}
              </span>
              {["actual_profit", "margin_pct", "customer.terms_days"]
                .filter((k) => row.values[k] != null)
                .map((k) => (
                  <span key={k}>
                    {label(k)} · {show(k, row.values[k], row.values)}
                    {k === "customer.terms_days" ? t(" 天", " days") : ""}
                  </span>
                ))}
              <small>
                {t(
                  "以上业务指标仅供本次核对。",
                  "These business measures are visible for this review only.",
                )}
              </small>
            </div>
          </>
        )}
      </Confirm>
    </div>
  )
}

export function Concepts({
  tools,
  answer,
  refresh,
}: {
  tools: Tools
  answer?: Answer
  refresh: () => void
}) {
  const { t } = useLang(),
    { workspace } = useApp(),
    { go } = useDesk()
  const { subject, view } = tools
  const { data, error, retry } = useQuery<Directory>("concepts?kind=" + subject.key)
  const [menu, set] = useState<Mode>(),
    [open, show] = useState(false),
    [assign, choose] = useState(false)
  const [words, search] = useState("")
  const rows =
    data?.results.filter((v) =>
      (v.title + " " + v.summary).toLowerCase().includes(words.trim().toLowerCase()),
    ) || []
  const applied = answer?.basis.concept
  const selected =
    answer?.sample === "matched" && view.selected?.length === 1 && view.selected[0].kind === "shipments"
      ? answer.rows.find((x) => x.id === view.selected?.[0].id)
      : null
  function close() {
    set(undefined)
    show(false)
    choose(false)
  }
  function apply(v: View) {
    close()
    go({ ...v, route: "/explore" })
  }
  function edit(intent: Mode["intent"], entry?: Entry) {
    choose(false)
    if (intent === "publish" && entry) go({ ...entry.parameters, route: "/explore" })
    set({ intent, entry })
  }
  if (view.library?.snapshot)
    return applied ? (
      <section className="ex-terms">
        <strong>
          {applied.title} · v{applied.version}
        </strong>{" "}
        {applied.summary}
      </section>
    ) : null
  if (!data?.publish && !data?.results.length && !applied && !error) return null
  return (
    <section className="ex-terms">
      <div className="ex-line">
        <button
          type="button"
          className="plain ex-folder"
          aria-expanded={open}
          onClick={() => (open ? close() : show(true))}
        >
          <BookOpenCheck size={15} />
          {t("企业口径", "Definitions")}
          <ChevronDown size={14} />
        </button>
        {applied && (
          <>
            <strong>
              <Lock size={12} />
              {applied.title} · v{applied.version}
            </strong>
            <span>{applied.summary}</span>
            <button type="button" className="plain link" onClick={() => apply({ kind: subject.key })}>
              {t("移除口径", "Remove definition")}
            </button>
            {applied.kind === "shipments" && (
              <Link
                className="plain link ex-end"
                to={
                  (commercial.includes(workspace.role)
                    ? "/analytics?report=profit"
                    : "/performance?report=volume") +
                  "&by=created&concept=" +
                  applied.id +
                  "." +
                  applied.version
                }
              >
                {t("按此口径分析", "Analyze definition")}
                <ArrowUpRight size={13} />
              </Link>
            )}
          </>
        )}
        {!menu && !applied && data?.publish && (
          <button
            className="plain link ex-end"
            type="button"
            disabled={!answer || !!answer.basis.at}
            onClick={() => {
              show(true)
              edit("publish")
            }}
          >
            {t("发布为企业口径", "Publish definition")}
          </button>
        )}
      </div>
      {applied && (
        <>
          <details className="ex-fixed-more">
            <summary>{t("查看固定条件与指标", "Fixed criteria and measures")}</summary>
            <Conditions entry={applied.parameters} tools={tools} />
          </details>
          {selected && staff.includes(workspace.role) && (
            <>
              <button type="button" className="btn tiny" onClick={() => choose(!assign)}>
                <ListPlus size={15} />
                {assign ? t("收起交办", "Hide assignment") : t("交办复核", "Assign review")} ·{" "}
                {selected.number}
              </button>
              {assign && answer && (
                <Assign
                  key={selected.id + "-" + answer.digest}
                  answer={answer}
                  row={selected}
                  done={() => {
                    choose(false)
                    refresh()
                  }}
                />
              )}
            </>
          )}
        </>
      )}
      {open && (
        <div className="ex-term-panel">
          {!data ? (
            <Load error={error} retry={retry} />
          ) : menu?.intent === "history" && menu.entry ? (
            <>
              <button type="button" className="plain link" onClick={() => set(undefined)}>
                {t("返回口径列表", "Back to definitions")}
              </button>
              <Versions tools={tools} entry={menu.entry} />
            </>
          ) : menu ? (
            <Publish
              tools={tools}
              menu={menu}
              answer={answer}
              list={data}
              exit={() => set(undefined)}
              applied={(v) => {
                retry()
                apply(v)
              }}
            />
          ) : (
            <>
              <div className="ex-line">
                <input
                  aria-label={t("查找企业口径", "Find definition")}
                  placeholder={t("按名称或说明查找", "Name or description")}
                  value={words}
                  onChange={(e) => search(e.target.value)}
                />
                <small>
                  {t("当前对象 ", "For ")}
                  {t(...subject.title)} · {rows.length}
                </small>
                <button
                  type="button"
                  className="icon ex-end"
                  onClick={close}
                  aria-label={t("收起口径列表", "Close definitions")}
                >
                  <X />
                </button>
              </div>
              {!rows.length && (
                <p>
                  {t(
                    "暂无可使用的口径。可先用语言或筛选器组合出业务条件。",
                    "No matching definitions. Use the assistant or filters to build criteria first.",
                  )}
                </p>
              )}
              <div className="ex-terms-list">
                {rows.map((v) => (
                  <article key={v.id}>
                    <div className="ex-line">
                      <strong>
                        {v.title} · v{v.version}
                      </strong>
                      <span>{v.summary}</span>
                      <button type="button" className="btn tiny ex-end" onClick={() => apply(v.view)}>
                        {t("应用口径", "Apply")}
                      </button>
                    </div>
                    <div className="ex-line">
                      <small>
                        {v.team_name || workspace.name} ·{" "}
                        {v.roles.map((k) => t(...roles[k])).join(" / ") ||
                          t("按原有权限", "Existing access")}{" "}
                        · {v.editor} · {timestamp(v.updated_at)}
                      </small>
                      {data.publish && (
                        <>
                          <button
                            type="button"
                            className="plain link ex-end"
                            onClick={() => edit("history", v)}
                          >
                            <History size={13} />
                            {t("版本记录", "History")}
                          </button>
                          <button
                            type="button"
                            className="plain link"
                            onClick={() => edit("publish", v)}
                          >
                            {t("修订口径", "Revise")}
                          </button>
                          <button type="button" className="plain link" onClick={() => edit("retire", v)}>
                            {t("停用", "Retire")}
                          </button>
                        </>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            </>
          )}
        </div>
      )}
    </section>
  )
}
