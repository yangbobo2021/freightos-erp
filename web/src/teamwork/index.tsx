// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { ChevronRight, Plus, SlidersHorizontal, Sparkles, Users } from "lucide-react"
import { useApp, useLang, useQuery, useDebounced, queryString } from "../api"
import { roles } from "../labels"
import { modes, categories, directions, type Vocabulary } from "../movement"
import { Heading, Empty, Flag, Load, Pager, Spinner } from "../ui"
import { exclusions, type Settings, type Team, type Queue, type Plan, type Picked } from "./data"
import { Setup } from "./settings"
import { Proposal, QueueLine } from "./preview"
import { Performance } from "./report"
import "./teamwork.css"

function Dispatch({
  team,
  types,
  scope,
  q,
}: {
  team: Team
  types: Vocabulary
  scope: string
  q: string
}) {
  const { t } = useLang(),
    { api } = useApp()
  const [status, filter] = useState(scope)
  const [term, change] = useState(q)
  const search = useDebounced(term)
  const [page, turn] = useState(1)
  const [items, choose] = useState<Picked[]>([])
  const [busy, wait] = useState(false)
  const [error, fail] = useState("")
  const [plan, show] = useState<Plan>()
  function reset(p = 1) {
    turn(p)
    choose([])
    fail("")
  }
  const { data: pageData, ...state } = useQuery<Queue>(
    "teams/" + team.id + "/queue?" + queryString({ page, scope: status, q: search }),
  )
  const r = term === search ? pageData : undefined
  const applicable = r?.results.filter((x) => x.applicable) || []
  const all = !!applicable.length && applicable.every((t) => items.some((i) => i.task === t.id))
  async function preview() {
    if (!r || busy || state.loading || !items.length) return
    wait(true)
    fail("")
    try {
      show(await api<Plan>("teams/" + team.id + "/preview", { data: { items }, version: team.version }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <div className="team-dispatch">
      <section className="card">
        <div className="team-filters">
          <select
            aria-label={t("任务范围", "Queue")}
            value={status}
            onChange={(e) => {
              filter(e.target.value)
              reset()
            }}
          >
            <option value="unowned">{t("可接的待派任务", "Eligible unassigned")}</option>
            <option value="team">{t("本团队在办", "Current team")}</option>
            <option value="available">{t("范围内全部任务", "All eligible work")}</option>
            <option value="any">{t("公司全部在办", "All open tasks")}</option>
          </select>
          <input
            type="search"
            value={term}
            maxLength={140}
            aria-label={t("搜索任务", "Search tasks")}
            placeholder={t("任务、单票或客户", "Task, job or customer")}
            onChange={(e) => {
              change(e.target.value)
              reset()
            }}
          />
        </div>
        <div className="team-batch">
          <label className="check">
            <input
              type="checkbox"
              aria-label={t("选择本页可派任务", "Select eligible page")}
              disabled={!applicable.length || busy || !team.active}
              checked={all}
              onChange={() =>
                choose(all ? [] : applicable.map((x) => ({ task: x.id, version: x.version })))
              }
            />
            {t("已选", "Selected")} {items.length} / {r?.count || 0}
          </label>
          <button
            className="btn primary"
            onClick={preview}
            disabled={!r || !team.active || !items.length || busy || state.loading}
          >
            {busy ? <Spinner /> : <Sparkles size={16} />}
            {t("建议分派", "Suggest assignments")}
          </button>
        </div>
        {error && (
          <div className="card-body">
            <Flag danger>{error}</Flag>
            <button
              className="btn tiny"
              onClick={() => {
                reset()
                state.retry()
              }}
            >
              {t("刷新队列", "Refresh queue")}
            </button>
          </div>
        )}
        {!r ? (
          <Load {...state} />
        ) : (
          <>
            {!r.results.length && (
              <Empty
                action={
                  status === "unowned" && !search ? (
                    <button
                      className="btn"
                      onClick={() => {
                        filter("available")
                        reset()
                      }}
                    >
                      {t("查看已分派任务", "Show assigned work")}
                    </button>
                  ) : undefined
                }
              >
                {t("此范围内暂无待办", "No open tasks in this queue")}
              </Empty>
            )}
            {r.results.map((x) => (
              <QueueLine
                key={x.id}
                item={x}
                types={types}
                now={r.now}
                selected={items.some((i) => i.task === x.id)}
                toggle={() => {
                  if (!team.active || busy) return
                  choose(
                    items.some((i) => i.task === x.id)
                      ? items.filter((i) => i.task !== x.id)
                      : [...items, { task: x.id, version: x.version }],
                  )
                }}
              />
            ))}
            <Pager page={page} total={r.count} onPage={reset} />
          </>
        )}
      </section>
      <aside className="card">
        <div className="team-cap">
          <h3>{t("成员在办量", "Capacity")}</h3>
          <p>{t("全公司在办数 / 本组上限", "Workspace open / team limit")}</p>
        </div>
        {(r?.team.seats || []).map((s) => (
          <div key={s.member} className="team-seat">
            <div>
              <strong>{s.person.name}</strong>
              <span>
                {s.open} / {s.capacity}
              </span>
            </div>
            <progress max={s.capacity} value={s.open} />
            <small>
              {t(...roles[s.person.role])} ·{" "}
              {s.reason
                ? t(...exclusions[s.reason])
                : s.open >= s.capacity
                  ? t("已满额", "Full")
                  : t("剩余 ", "Free ") + (s.capacity - s.open)}
            </small>
          </div>
        ))}
        <Link to="/rules" className="team-rules">
          {t("设置节点触发规则", "Milestone rules")} <ChevronRight size={15} />
        </Link>
      </aside>
      {plan && (
        <Proposal
          team={team}
          types={types}
          proposal={plan}
          selection={items}
          close={() => show(undefined)}
          done={() => {
            show(undefined)
            reset()
          }}
        />
      )}
    </div>
  )
}

export default function Teamwork() {
  const { t } = useLang()
  const { workspace } = useApp()
  const [params, set] = useSearchParams()
  const { data, ...state } = useQuery<Settings>("teams")
  const [edit, config] = useState<Team | "new">()
  const id = Number(params.get("team"))
  const [pending, remember] = useState<Pick<Team, "id" | "version">>()
  const team = params.has("team") ? data?.teams.find((x) => x.id === id) : data?.teams[0]
  const changing = !!pending && (id !== pending.id || !team || team.version < pending.version)
  useEffect(() => {
    if (pending && (!changing || state.error)) remember(undefined)
  }, [pending, changing, state.error])
  const reporting = params.get("view") === "performance"
  function select(id: number) {
    set({ team: String(id), ...(reporting ? { view: "performance" } : {}) })
  }
  const restriction =
    team && data
      ? ([
          [team.modes, modes],
          [team.directions, directions],
          [team.categories, categories],
          [team.types, data.types],
        ] as [string[], Vocabulary][])
      : []
  const filters = restriction.flatMap(([keys, vocab]) => keys.map((k) => t(...vocab[k])))
  return (
    <div className="teamwork">
      <Heading
        title={t("团队分派", "Team assignments")}
        subtitle={
          t("核对目标时限、可接数量和实际办理结果", "Review deadlines, capacity and outcomes") +
          " · " +
          workspace.time_zone
        }
        back="/tasks"
        actions={
          <>
            <Link className="btn" to="/duties">
              {t("岗位交接", "Responsibility handover")}
            </Link>
            <Link className="btn" to="/rules">
              {t("节点规则", "Rules")}
            </Link>
            <button className="btn" disabled={!data} onClick={() => config("new")}>
              <Plus size={16} />
              {t("新建团队", "New team")}
            </button>
          </>
        }
      />
      {!data || changing ? (
        <Load {...state} />
      ) : !team && data.teams.length ? (
        <Empty
          action={
            <button className="btn" onClick={() => select(data.teams[0].id)}>
              {t("返回首个团队", "Open first team")}
            </button>
          }
        >
          {t("本机构没有指定的团队。", "This team is unavailable in this office.")}
        </Empty>
      ) : !team ? (
        <section className="card team-start">
          <Users size={28} />
          <h2>{t("建立经办团队", "Set up your team")}</h2>
          <p>
            {t(
              "按业务分工设置范围和在办上限。选好团队即可预览建议，确认后才会改变负责人。",
              "Choose eligible work and limits per member. Preview assignments before changing any owner.",
            )}
          </p>
          <button className="btn primary" onClick={() => config("new")}>
            {t("配置首个团队", "Configure first team")}
          </button>
        </section>
      ) : (
        <div className="stack">
          <section className="card team-bar">
            <select
              aria-label={t("经办团队", "Handling team")}
              value={team.id}
              onChange={(e) => select(Number(e.target.value))}
            >
              {data.teams.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                  {!x.active && t(" · 暂停", " · Paused")}
                </option>
              ))}
            </select>
            <div>
              <b>
                {t("紧急 ", "Urgent ")}
                {team.urgent} min　{t("普通 ", "Normal ")}
                {team.minutes} min
              </b>
              <small>
                {filters.length
                  ? filters.join(" · ")
                  : t(
                      "不限运输方式、方向、货类和任务类型",
                      "All modes, directions, cargo and task types",
                    )}
              </small>
            </div>
            <button className="btn tiny" onClick={() => config(team)}>
              <SlidersHorizontal size={14} />
              {t("调整团队", "Edit team")}
            </button>
          </section>
          <div className="switcher">
            {[false, true].map((report) => (
              <button
                className={report === reporting ? "chosen" : ""}
                key={String(report)}
                onClick={() => {
                  const p = new URLSearchParams(params)
                  if (report) p.set("view", "performance")
                  else p.delete("view")
                  set(p)
                }}
              >
                {report ? t("办理表现", "Performance") : t("分派队列", "Assignment queue")}
              </button>
            ))}
          </div>
          {reporting ? (
            <Performance team={team} types={data.types} key={team.id} />
          ) : (
            <>
              {!team.active && (
                <Flag>
                  {t("团队已暂停，新任务留在待分派队列。", "Paused. New work stays unassigned.")}
                </Flag>
              )}
              <Dispatch
                key={team.id + "." + team.version}
                team={team}
                types={data.types}
                scope={params.get("scope") || "unowned"}
                q={params.get("q") || ""}
              />
            </>
          )}
        </div>
      )}
      {edit && data && (
        <Setup
          team={edit === "new" ? undefined : edit}
          config={data}
          close={() => config(undefined)}
          done={(saved) => {
            remember({ id: saved.id, version: saved.version })
            config(undefined)
            select(saved.id)
          }}
        />
      )}
    </div>
  )
}
