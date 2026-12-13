// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { KeyRound, Search, Users, RefreshCw } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { roles } from "../labels"
import { Empty, Heading, Load } from "../ui"
import type { Member } from "../types"
import { Password } from "../settings"
import "./people.css"

type Teammate = Member & { seats: { team: string; away_until: string | null }[] }
export default function People() {
  const { t, lang } = useLang()
  const { workspace, user, session } = useApp()
  const list = useQuery<Teammate[]>("team")
  const [term, search] = useState("")
  const [role, select] = useState("")
  const [password, show] = useState(false)
  const words = term.toLocaleLowerCase().split(/\s+/).filter(Boolean)
  const items = (list.data || [])
    .filter((p) => {
      const info = [p.username, p.name, ...roles[p.role], ...(p.seats || []).map((s) => s.team)]
        .join(" ")
        .toLocaleLowerCase()
      return (!role || p.role === role) && words.every((w) => info.includes(w))
    })
    .sort((a, b) => a.name.localeCompare(b.name, lang))
  const visibleRoles = new Set(list.data?.map((p) => p.role))
  return (
    <section className="personnel">
      <Heading
        title={t("团队名录", "Team directory")}
        subtitle={workspace.name + " · " + user.name + " · " + t(...roles[workspace.role])}
        actions={
          <>
            {!!session.portals?.length && (
              <a href="/client/" className="btn">
                {t("客户门户", "Client portal")}
              </a>
            )}
            <button className="btn" onClick={() => show(true)}>
              <KeyRound size={15} />
              {t("修改密码", "Change password")}
            </button>
          </>
        }
      />
      <div className="card">
        <div className="personnel-search">
          <label>
            <Search size={16} />
            <input
              type="search"
              value={term}
              onChange={(e) => search(e.target.value)}
              aria-label={t("检索人员", "Find a member")}
              placeholder={t("查找姓名、账号或班组…", "Name, username or team…")}
            />
          </label>
          <select
            aria-label={t("筛选岗位", "Filter role")}
            value={role}
            onChange={(e) => select(e.target.value)}
          >
            <option value="">{t("全部岗位", "All roles")}</option>
            {workspace.roles
              .filter((r) => visibleRoles.has(r))
              .map((r) => (
                <option key={r} value={r}>
                  {t(...roles[r])}
                </option>
              ))}
          </select>
          <button
            className="icon"
            onClick={list.retry}
            disabled={list.loading}
            aria-label={t("刷新名录", "Refresh members")}
          >
            <RefreshCw size={15} />
          </button>
        </div>
        {!list.data ? (
          <Load {...list} />
        ) : (
          <>
            <div className="personnel-total">
              <Users size={15} />
              {t("有效成员", "Active members")} · {items.length} / {list.data.length}
            </div>
            {items.length ? (
              <ul>
                {items.map((member) => (
                  <li key={member.id}>
                    <div>
                      <span className="avatar">{member.name[0]?.toUpperCase()}</span>
                      <div>
                        <b>{member.name}</b>
                        <small>@{member.username}</small>
                      </div>
                    </div>
                    <span>{t(...roles[member.role])}</span>
                    <div>
                      {member.seats?.map((s) => (
                        <span key={s.team}>
                          {s.team}
                          {s.away_until && (
                            <small>
                              {t("离岗至 ", "Away through ")}
                              {s.away_until}
                            </small>
                          )}
                        </span>
                      ))}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty>{t("没有符合条件的成员。", "No matching members.")}</Empty>
            )}
          </>
        )}
      </div>
      <p className="hint">
        {t(
          "仅显示本机构有效成员及在用班组。权限调整请联系管理员。",
          "Current members and active teams in this office. Contact an administrator for permission changes.",
        )}
      </p>
      {password && <Password close={() => show(false)} />}
    </section>
  )
}
