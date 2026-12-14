// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { ArrowRightLeft, History, RefreshCw, UsersRound } from "lucide-react"
import { useQuery, useDebounced, queryString, useApp, useLang } from "../api"
import { type Page } from "../types"
import { roles, timestamp } from "../labels"
import { Empty, Flag, Heading, Load, Pager } from "../ui"
import {
  groups,
  handle,
  labels,
  key,
  type Book,
  type Group,
  type Colleague,
  type Kind,
  type Receipt,
  type Roster,
  type Row,
} from "./data"
import { Line } from "./line"
import { Preview, ReceiptView } from "./preview"
import "./style.css"

function People({ data, current }: { data: Roster; current?: Colleague }) {
  const { t } = useLang()
  const [q, search] = useState("")
  const term = q.trim().toLocaleLowerCase()
  const people = data.people.filter((p) =>
    (handle(p) + " " + t(...roles[p.role])).toLocaleLowerCase().includes(term),
  )
  return (
    <aside className="card duty-people">
      <div className="duty-find">
        <h2>
          <UsersRound size={16} />
          {t("机构成员", "Office members")} <small>{people.length}</small>
        </h2>
        <input
          type="search"
          aria-label={t("筛选成员", "Filter members")}
          value={q}
          onChange={(e) => search(e.target.value)}
          placeholder={t("姓名、账号或岗位", "Name, username or role")}
        />
      </div>
      <nav aria-label={t("在办工作负责人", "Current owners")}>
        {people.map((p) => (
          <Link
            key={p.id}
            to={"/duties/" + p.id}
            aria-current={current?.id === p.id ? "page" : undefined}
          >
            <strong>{p.name}</strong>
            <small className={p.missing ? "duty-alert" : ""}>
              {p.missing ? t("缺口 ", "Gap ") + p.missing : p.responsibility + p.counts.review}
            </small>
            <small>
              {t(...roles[p.role])} · @{p.username}
            </small>
            {!p.active ? (
              <small className="duty-alert">{t("停用", "Inactive")}</small>
            ) : p.away ? (
              <small>{t("离岗", "Away")}</small>
            ) : null}
          </Link>
        ))}
        {!people.length && <div className="card-body hint">{t("没有相符成员", "No match")}</div>}
      </nav>
    </aside>
  )
}

type Show = { open: (id: number) => void }
function RecordList({ data, mid, open }: { data: Roster; mid: string } & Show) {
  const { t } = useLang()
  const [q, search] = useState(""),
    [member, select] = useState(mid),
    [page, go] = useState(1)
  const term = useDebounced(q)
  const res = useQuery<Page<Receipt>>("duty-transfers?" + queryString({ page, member, q: term }))
  return (
    <section className="card">
      <div className="card-header duty-tools">
        <select
          aria-label={t("涉及成员", "Member involved")}
          value={member}
          onChange={(e) => {
            go(1)
            select(e.target.value)
          }}
        >
          <option value="">{t("全部成员", "All members")}</option>
          {data.people.map((p) => (
            <option key={p.id} value={p.id}>
              {handle(p)}
            </option>
          ))}
        </select>
        <input
          aria-label={t("查找交接", "Search handovers")}
          type="search"
          maxLength={120}
          placeholder={t("编号或交接依据", "Number or reason")}
          value={q}
          onChange={(e) => {
            search(e.target.value)
            go(1)
          }}
        />
      </div>
      {!res.data || q !== term ? (
        <Load {...res} />
      ) : (
        <>
          {res.data.results.length ? (
            <ul className="duty-history">
              {res.data.results.map((r) => (
                <li key={r.id}>
                  <div>
                    <button className="link" onClick={() => open(r.id)}>
                      {r.number}
                    </button>
                    <small>{timestamp(r.created_at)}</small>
                  </div>
                  <div>
                    <strong>
                      {handle(r.previous)} → {handle(r.recipient)}
                    </strong>
                    <span>{r.reason}</span>
                  </div>
                  <div>
                    <b>
                      {t("交接 ", "Items ")}
                      {r.count}
                    </b>
                    <small>
                      {t("主管 ", "By ")}
                      {r.actor.name}
                    </small>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <Empty>{t("暂无交接凭据", "No handover records")}</Empty>
          )}
          <Pager page={page} total={res.data.count} onPage={go} />
        </>
      )}
    </section>
  )
}

function Work({ member, open }: { member: Colleague } & Show) {
  const { t } = useLang()
  const { refresh } = useApp()
  const [group, choose] = useState<Group | "">(""),
    [q, search] = useState(""),
    [page, go] = useState(1),
    [missing, gaps] = useState(false),
    [kind, filter] = useState("")
  const [picked, pick] = useState<string[]>([]),
    [batch, plan] = useState<Row[]>()
  const term = useDebounced(q)
  const res = useQuery<Book>(
    "duties/" + member.id + "?" + queryString({ page, q: term, group, kind, missing: missing ? 1 : "" }),
  )
  const direct = res.data?.results.filter((r) => r.group === "direct") || []
  const selected = direct.filter((r) => picked.includes(key(r)))
  const total = member.counts.review + member.responsibility
  const reset = (n = 1) => {
    go(n)
    pick([])
  }
  const parts = Object.keys(groups(t)) as Group[]
  const options = [...new Set([...Object.keys(member.channels), ...(kind ? [kind] : [])])] as Kind[]
  return (
    <section className="card duty-work">
      <div className="card-header">
        <div>
          <h2>{handle(member)}</h2>
          <small>
            {t(...roles[member.role])} · {member.active ? t("在用", "Active") : t("已停用", "Inactive")}
            {member.away ? t(" · 有离岗安排", " · Away") : ""}
          </small>
        </div>
        <Link className="btn tiny" to={"/duties/" + member.id + "?view=history"}>
          <History size={15} />
          {t("交接记录", "History")}
        </Link>
      </div>
      <div className="duty-filters">
        <div className="duty-tabs">
          <button
            aria-pressed={!group}
            onClick={() => {
              choose("")
              filter("")
              reset()
            }}
          >
            {t("全部", "All")} {total}
          </button>
          {parts.map((k) => (
            <button
              key={k}
              aria-pressed={group === k}
              onClick={() => {
                choose(k)
                filter("")
                reset()
              }}
            >
              {groups(t)[k]} {member.counts[k]}
            </button>
          ))}
        </div>
        <div className="duty-tools">
          <input
            aria-label={t("查找在办工作", "Search open items")}
            type="search"
            maxLength={120}
            value={q}
            onChange={(e) => {
              search(e.target.value)
              reset()
            }}
            placeholder={t("编号、客户或事项", "Number, customer or title")}
          />
          {(!!kind || options.length > 1) && (
            <select
              value={kind}
              onChange={(e) => {
                filter(e.target.value)
                choose("")
                reset()
              }}
              aria-label={t("工作类型", "Work type")}
            >
              <option value="">{t("全部类型", "All types")}</option>
              {options.map((k) => (
                <option key={k} value={k}>
                  {labels(t)[k]} · {member.channels[k] || 0}
                </option>
              ))}
            </select>
          )}
          {!!(member.missing || missing) && (
            <label className="check">
              <input
                type="checkbox"
                checked={missing}
                onChange={(e) => {
                  gaps(e.target.checked)
                  reset()
                }}
              />
              {t("只看责任缺口", "Only gaps")} · {member.missing}
            </label>
          )}
        </div>
        {group === "queue" && (
          <Flag>
            {t(
              "团队分派要复核接单能力。受控任务需回到原业务核实办理条件。",
              "Team routing checks capacity. Controlled tasks follow the original workflow.",
            )}
          </Flag>
        )}
        {(group === "review" || group === "source") && (
          <Flag>
            {group === "review"
              ? t(
                  "经办人保持不变。缺少独立复核人时，由管理员补足具备资格的其他成员。",
                  "Original makers are preserved. If no independent reviewer is eligible, an administrator can assign a qualified colleague.",
                )
              : t(
                  "请打开原记录办理。修改账单或恢复客户仍需符合原业务权限。",
                  "Open the record to continue. Bill edits and restoring customers still require the original permissions.",
                )}
          </Flag>
        )}
      </div>
      {!res.data || q !== term ? (
        <Load {...res} />
      ) : (
        <>
          {direct.length > 0 && (
            <div className="duty-select">
              <label className="check">
                <input
                  type="checkbox"
                  checked={selected.length === direct.length}
                  ref={(el) => {
                    if (el) el.indeterminate = !!selected.length && selected.length < direct.length
                  }}
                  onChange={(e) => pick(e.target.checked ? direct.map(key) : [])}
                />
                {t("本页可交接", "Transferable on page")} · {selected.length}/{direct.length}
              </label>
              <button
                className="btn primary"
                disabled={!selected.length || res.loading}
                onClick={() => plan(selected)}
              >
                <ArrowRightLeft size={15} />
                {t("预览交接", "Preview handover")}
              </button>
            </div>
          )}
          {!res.data.results.length ? (
            <Empty>
              {total
                ? t("没有相符工作", "No matching items")
                : t("名下没有在办工作", "No open items assigned")}
            </Empty>
          ) : (
            <ul className="duty-list">
              {res.data.results.map((row) => (
                <Line
                  key={key(row)}
                  row={row}
                  checked={picked.includes(key(row))}
                  change={() =>
                    pick((keys) =>
                      keys.includes(key(row)) ? keys.filter((k) => k !== key(row)) : [...keys, key(row)],
                    )
                  }
                />
              ))}
            </ul>
          )}
          <Pager page={page} total={res.data.count} onPage={reset} />
        </>
      )}
      {batch && (
        <Preview
          items={batch}
          member={member}
          close={() => {
            plan(undefined)
            res.retry()
          }}
          done={(record) => {
            plan(undefined)
            reset()
            refresh()
            open(record.id)
          }}
        />
      )}
    </section>
  )
}

export default function Duties() {
  const { t } = useLang()
  const { workspace, refresh } = useApp()
  const { id } = useParams()
  const [params] = useSearchParams(),
    history = params.get("view") === "history"
  const [record, open] = useState<number>()
  const res = useQuery<Roster>("duties"),
    data = res.data
  const current = id ? data?.people.find((c) => String(c.id) === id) : data?.people[0]
  const back = id ? "/duties/" + id : "/duties"
  return (
    <>
      <Heading
        title={history ? t("交接记录", "Handover history") : t("岗位交接", "Responsibility handover")}
        subtitle={workspace.name + " · " + workspace.time_zone + (data ? " · " + data.day : "")}
        back={history ? back : "/settings"}
        actions={
          <>
            <button className="btn" disabled={res.loading} onClick={refresh}>
              <RefreshCw size={15} />
              {t("刷新", "Refresh")}
            </button>
            <Link className="btn" to="/teamwork">
              {t("团队分派", "Team assignments")}
            </Link>
            {!history && (
              <Link className="btn" to="/duties?view=history">
                <History size={15} />
                {t("全部交接记录", "All handovers")}
              </Link>
            )}
          </>
        }
      />
      {!data ? (
        <Load {...res} />
      ) : history ? (
        <RecordList data={data} mid={id || ""} open={open} />
      ) : (
        <>
          <div className="duty-summary">
            <span>
              <strong>{data.people.filter((p) => p.active).length}</strong>{" "}
              {t("有效成员", "Active members")}
            </span>
            <span>
              <strong>{data.reviewers.leads}</strong> {t("主管或管理员", "Office leads")}
            </span>
            <span>
              <strong>{data.reviewers.finance}</strong> {t("具备账务复核权限", "Billing reviewers")}
            </span>
            <small>
              {t("独立复核时逐笔排除经办人。", "Makers are excluded from their own reviews.")}
            </small>
          </div>
          <div className="duty-grid">
            <People data={data} current={current} />
            {current ? (
              <Work key={current.id} member={current} open={open} />
            ) : (
              <Empty
                action={
                  <Link className="link" to="/duties">
                    {t("返回成员列表", "View all members")}
                  </Link>
                }
              >
                {t("本机构未找到该成员", "Member not found in this office")}
              </Empty>
            )}
          </div>
        </>
      )}
      {record !== undefined && <ReceiptView id={record} close={() => open(undefined)} />}
    </>
  )
}
