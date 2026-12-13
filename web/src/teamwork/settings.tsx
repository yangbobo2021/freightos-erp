// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Trash2, Plus } from "lucide-react"
import { useApp, useLang } from "../api"
import { roles } from "../labels"
import { categories, directions, modes, type Vocabulary } from "../movement"
import { FormFooter, Modal, useSubmit } from "../ui"
import type { Settings, Team, Person } from "./data"

type Place = {
  person: Person
  member: number
  capacity: number
  active: boolean
  away_until: string | null
}
function Scope({
  label,
  options,
  values,
  set,
}: {
  label: string
  options: Vocabulary
  values: string[]
  set: (values: string[]) => void
}) {
  const { t } = useLang()
  return (
    <details className="team-scope">
      <summary>
        <span>{label}</span>
        <b>{values.length ? values.map((k) => t(...options[k])).join(" · ") : t("全部", "All")}</b>
      </summary>
      <div>
        {Object.entries(options).map(([key, [zh, en]]) => (
          <label className="check" key={key}>
            <input
              type="checkbox"
              checked={values.includes(key)}
              onChange={(e) =>
                set(e.target.checked ? [...values, key] : values.filter((v) => v !== key))
              }
            />
            {t(zh, en)}
          </label>
        ))}
      </div>
    </details>
  )
}
export function Setup({
  team,
  config,
  close,
  done,
}: {
  team?: Team
  config: Settings
  close: () => void
  done: (id: number) => void
}) {
  const { t } = useLang()
  const { api, notice, refresh } = useApp()
  const [members, setMembers] = useState<Place[]>(team?.seats || [])
  const [mode, setMode] = useState(team?.modes || [])
  const [direction, setDirection] = useState(team?.directions || [])
  const [category, setCategory] = useState(team?.categories || [])
  const [type, setType] = useState(team?.types || [])
  const [add, setAdd] = useState("")
  const options = config.people.filter((p) => !members.some((s) => s.member === p.id))
  const select = options.find((p) => p.id === Number(add))
  function change(s: Place, v: Partial<Place>) {
    setMembers(members.map((item) => (item === s ? { ...s, ...v } : item)))
  }
  const submit = useSubmit(async (form, key) => {
    const row = await api<Team>("teams", {
      data: {
        id: team?.id,
        name: form.get("name"),
        minutes: form.get("minutes"),
        urgent: form.get("urgent"),
        active: form.has("active"),
        modes: mode,
        directions: direction,
        categories: category,
        types: type,
        seats: members.map(({ member, active, capacity, away_until }) => ({
          member,
          active,
          capacity,
          away_until: away_until || null,
        })),
      },
      version: team?.version,
      key,
    })
    notice(t("团队配置已保存", "Team saved"))
    refresh()
    done(row.id)
  })
  return (
    <Modal
      title={team ? t("调整团队", "Edit team") : t("新建团队", "New team")}
      close={close}
      locked={submit.busy}
      size="large"
    >
      <form onSubmit={submit.run}>
        <div className="modal-body stack team-setup">
          <div className="form-grid">
            <label className="full">
              {t("团队名称", "Team name")}
              <input
                autoFocus
                name="name"
                maxLength={100}
                required
                defaultValue={team?.name}
                placeholder={t("例，华东空运进口组", "e.g. Air import desk")}
              />
            </label>
            <label>
              {t("普通任务目标（分钟）", "Normal target (min)")}
              <input
                name="minutes"
                type="number"
                min={1}
                max={525600}
                required
                defaultValue={team?.minutes || 480}
              />
            </label>
            <label>
              {t("紧急任务目标（分钟）", "Urgent target (min)")}
              <input
                name="urgent"
                type="number"
                min={1}
                max={525600}
                required
                defaultValue={team?.urgent || 60}
              />
            </label>
          </div>
          <div>
            <h3>{t("承接范围", "Eligible work")}</h3>
            <p>
              {t(
                "各项留空表示不限。计时从任务创建开始，业务到期日更早时沿用更早的时限。",
                "Leave a filter empty to accept all. Elapsed time starts at task creation. An earlier due date takes precedence.",
              )}
            </p>
            <Scope label={t("运输方式", "Mode")} options={modes} values={mode} set={setMode} />
            <Scope
              label={t("业务方向", "Direction")}
              options={directions}
              values={direction}
              set={setDirection}
            />
            <Scope label={t("货类", "Cargo")} options={categories} values={category} set={setCategory} />
            <Scope
              label={t("任务类型", "Task type")}
              options={config.types}
              values={type}
              set={setType}
            />
          </div>
          <div>
            <h3>
              {t("经办成员", "Operators")} · {members.length}
            </h3>
            <p>
              {t(
                "在办上限按本公司全部可见在办任务计算。停接至所选日期当日结束，已有任务继续保留。",
                "Capacity counts all visible open tasks in this workspace. Away dates are inclusive and keep existing assignments.",
              )}
            </p>
            {members.map((s) => (
              <div className="team-member" key={s.member}>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={s.active}
                    disabled={!s.person.active && !s.active}
                    onChange={(e) => change(s, { active: e.target.checked })}
                  />
                  <span>
                    {s.person.name}
                    <small>
                      {t(...roles[s.person.role])} · {s.person.username}{" "}
                      {!s.person.active && t("已停用", "Inactive")}
                    </small>
                  </span>
                </label>
                <label>
                  {t("在办上限", "Capacity")}
                  <input
                    type="number"
                    min={1}
                    max={1000}
                    value={s.capacity || ""}
                    required
                    onChange={(e) => change(s, { capacity: Number(e.target.value) })}
                  />
                </label>
                <label>
                  {t("停接至", "Away through")}
                  <input
                    type="date"
                    value={s.away_until || ""}
                    onChange={(e) => change(s, { away_until: e.target.value })}
                  />
                </label>
                <button
                  type="button"
                  className="icon"
                  aria-label={t("移除", "Remove ") + s.person.name}
                  onClick={() => setMembers(members.filter((item) => item !== s))}
                >
                  <Trash2 size={16} />
                </button>
              </div>
            ))}
            {options.length > 0 && (
              <div className="team-add">
                <select
                  aria-label={t("选择成员", "Select member")}
                  value={add}
                  onChange={(e) => setAdd(e.target.value)}
                >
                  <option value="">{t("从本公司选择成员", "Choose an operator")}</option>
                  {options.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} · {t(...roles[p.role])} · {p.username}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className="btn"
                  disabled={!select}
                  onClick={() => {
                    if (select) {
                      setMembers([
                        ...members,
                        {
                          member: select.id,
                          person: select,
                          capacity: 12,
                          away_until: null,
                          active: true,
                        },
                      ])
                      setAdd("")
                    }
                  }}
                >
                  <Plus size={15} />
                  {t("加入团队", "Add member")}
                </button>
              </div>
            )}
          </div>
          <label className="check">
            <input name="active" type="checkbox" defaultChecked={team?.active ?? true} />
            <span>
              {t("启用新分派", "Accept new work")}
              <small>
                {t(
                  "暂停后，原有节点规则仍会创建待分派任务。",
                  "Pausing keeps the existing rules and queues their tasks without assigning them.",
                )}
              </small>
            </span>
          </label>
        </div>
        <FormFooter close={close} error={submit.error} busy={submit.busy} />
      </form>
    </Modal>
  )
}
