// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ArrowDownLeft, ArrowUpRight, RefreshCw, MailOpen } from "lucide-react"
import { Link, useParams } from "react-router-dom"
import { useApp, useLang, useQuery, useDebounced, queryString } from "../api"
import { leads, ops } from "../labels"
import { Add, Heading, Empty, Flag, Load, Pager, Status } from "../ui"
import type { Page } from "../types"
import { Agreement, type EditLink } from "./agreement"
import { Terms, states, names, type Connection } from "./scope"
import { Compose } from "./compose"
import { ReadTransfer } from "./detail"
import { Mailbox } from "./list"
import { Sections } from "./sections"
import "./handover.css"

export default function Handover() {
  const { section, id } = useParams()
  if (id) return <ReadTransfer />
  if (section === "in" || section === "out") return <Mailbox out={section === "out"} />
  return <Connections />
}
function Connections() {
  const [compose, prepare] = useState<Connection>()
  const { workspace } = useApp()
  const { t } = useLang()
  const [page, turn] = useState(1),
    [search, set] = useState(""),
    [direction, choose] = useState("")
  const [edit, show] = useState<EditLink>()
  const q = useDebounced(search)
  const { data, ...state } = useQuery<Page<Connection>>(
    "office-links?" + queryString({ q, direction, page }),
  )
  const lead = leads.includes(workspace.role)
  const ready = !!workspace.code
  return (
    <>
      <Heading
        title={t("机构交接", "Office transfers")}
        subtitle={[workspace.name, workspace.code, workspace.country].filter(Boolean).join(" · ")}
        actions={
          lead &&
          ready && (
            <>
              <button className="btn" onClick={() => show({ action: "join" })}>
                <MailOpen size={16} />
                {t("接收邀请", "Review invitation")}
              </button>
              <Add onClick={() => show({ action: "invite" })}>{t("发起授权", "Invite office")}</Add>
            </>
          )
        }
      />
      <div className="stack">
        <Sections />
        {compose && <Compose link={compose} close={() => prepare(undefined)} />}
        {!ready && lead && (
          <Flag>
            {t("先在机构资料中设置代码，再建立合作关系。", "Add an office code before connecting.")}{" "}
            <Link className="link" to="/settings">
              {t("机构资料", "Office profile")}
            </Link>
          </Flag>
        )}
        <section className="card">
          <div className="xl-tools">
            <h2>{t("授权关系", "Connections")}</h2>
            <input
              type="search"
              aria-label={t("搜索授权", "Search connections")}
              placeholder={t("对方机构、代理或授权号", "Office, agent or connection")}
              maxLength={100}
              value={search}
              onChange={(e) => {
                set(e.target.value)
                turn(1)
              }}
            />
            <select
              aria-label={t("方向", "Direction")}
              value={direction}
              onChange={(e) => {
                choose(e.target.value)
                turn(1)
              }}
            >
              <option value="">{t("全部方向", "Both ways")}</option>
              <option value="out">{t("发往对方", "Outgoing")}</option>
              <option value="in">{t("来自对方", "Incoming")}</option>
            </select>
            <button
              className="icon"
              aria-label={t("刷新授权", "Refresh connections")}
              onClick={state.retry}
            >
              <RefreshCw size={16} />
            </button>
          </div>
          {!data ? (
            <Load {...state} />
          ) : (
            <>
              {!data.results.length && (
                <Empty>
                  {q || direction
                    ? t("没有匹配的授权", "No matching connections")
                    : t(
                        "暂无授权。由发件方主管发起，双方分别核对代理档案与可共享内容。",
                        "No connections. The sending lead invites the other office to verify agent records and scope.",
                      )}
                </Empty>
              )}
              {data.results.map((row) => {
                const out = row.direction === "out"
                return (
                  <article className="xl-line" key={row.id}>
                    <div>
                      <div className="xl-route">
                        {out ? <ArrowUpRight size={16} /> : <ArrowDownLeft size={16} />}
                        {out ? t("发往", "To") : t("来自", "From")} · {row.number}{" "}
                        <Status value={row.state} text={t(...states[row.state])} />
                      </div>
                      <h3>{names(row)}</h3>
                      <small>
                        {t("本地档案", "Local agent")} · {row.agent.name}
                      </small>
                    </div>
                    <div>
                      <Terms scope={row.scope} />
                      <small>
                        {t("有效至", "Through")} {row.until} · {row.zone}
                      </small>
                    </div>
                    <div className="actions">
                      {out && row.state === "active" && ops.includes(workspace.role) && (
                        <button className="btn primary" onClick={() => prepare(row)}>
                          {t("准备交接", "Prepare transfer")}
                        </button>
                      )}
                      <button className="btn" onClick={() => show({ action: "inspect", row })}>
                        {row.code ? t("查看核对码", "View code") : t("详情", "Details")}
                      </button>
                      {lead && row.state === "review" && out && (
                        <button className="btn primary" onClick={() => show({ action: "confirm", row })}>
                          {t("核准", "Approve")}
                        </button>
                      )}
                      {lead && !["expired", "closed"].includes(row.state) && (
                        <button
                          className="plain negative"
                          onClick={() => show({ action: "close", row })}
                        >
                          {t("终止", "End")}
                        </button>
                      )}
                    </div>
                  </article>
                )
              })}
              <Pager page={page} total={data.count} onPage={turn} />
            </>
          )}
        </section>
      </div>
      {edit && (
        <Agreement
          edit={edit}
          close={() => show(undefined)}
          done={(row) => {
            turn(1)
            choose("")
            set("")
            show(row.code ? { action: "inspect", row } : undefined)
          }}
        />
      )}
    </>
  )
}
