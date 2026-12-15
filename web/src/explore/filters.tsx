// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Check, Plus, X, SlidersHorizontal } from "lucide-react"
import { useLang } from "../api"
import type { Facts, View } from "../companion/types"
import { combine, operators, projected, useText, type Subject, type Field, type Update } from "./data"

export type Tools = { view: View; subject: Subject; all: Subject[]; fields: Field[]; update: Update }
const none = ["missing", "present", "today", "this_month", "this_year"]
function choices(f: Field) {
  const time = f.type === "date" || f.type === "instant"
  const numbers = ["integer", "decimal"].includes(f.type)
  if (f.type === "json") return ["missing", "present"]
  return [
    "eq",
    "ne",
    ...(time || numbers ? ["gt", "gte", "lt", "lte", "between"] : []),
    ...(time ? none.slice(2) : []),
    ...(f.type === "text" ? ["contains", "starts", "ends"] : []),
    "in",
    "missing",
    "present",
  ]
}
export function Options({ fields }: { fields: Field[] }) {
  const { t } = useLang()
  const groups = new Map<string, Field[]>()
  for (const f of fields) {
    const group = f.key.includes(".")
      ? t(...f.title).split(" / ")[0]
      : f.computed
        ? t("计算指标", "Calculated")
        : t("本对象", "Record")
    groups.set(group, [...(groups.get(group) || []), f])
  }
  return (
    <>
      {[...groups].map(([group, list]) => (
        <optgroup key={group} label={group}>
          {list.map((f) => (
            <option key={f.key} value={f.key}>
              {t(...f.title)}
              {f.unit && !f.unit.includes("currency") && f.unit.length < 10 ? " · " + f.unit : ""}
            </option>
          ))}
        </optgroup>
      ))}
    </>
  )
}
function Editor({
  fields,
  item,
  save,
  cancel,
}: {
  fields: Field[]
  item?: Facts
  save: (e: Facts) => void
  cancel?: () => void
}) {
  const { t, by, show } = useText(fields)
  const [name, choose] = useState(
    String(item?.field || fields.find((f) => f.choices.length)?.key || fields[0].key),
  )
  const f = by[name] || fields[0]
  const [op, change] = useState(String(item?.op || choices(f)[0]))
  const options = f.type === "boolean" ? ["true", "false"] : f.choices
  const list = ["between", "in"].includes(op)
  return (
    <form
      className="ex-form"
      onSubmit={(event) => {
        event.preventDefault()
        const form = new FormData(event.currentTarget)
        const raw = String(form.get("value") || "").trim()
        const value = list ? raw.split(/\s*[,，、]\s*/) : raw
        save({ field: f.key, op, ...(none.includes(op) ? {} : { value }) })
      }}
    >
      <label>
        {t("字段", "Field")}
        <select
          value={f.key}
          onChange={(e) => {
            choose(e.target.value)
            change(choices(by[e.target.value])[0])
          }}
        >
          <Options fields={fields} />
        </select>
      </label>
      <label>
        {t("比较方式", "Comparison")}
        <select value={op} onChange={(e) => change(e.target.value)}>
          {choices(f).map((o) => (
            <option key={o} value={o}>
              {t(...operators[o])}
            </option>
          ))}
        </select>
      </label>
      {!none.includes(op) && (
        <label key={name + op}>
          {t("条件值", "Value")}
          {f.unit === "%" ? " (%)" : ""}
          {options.length > 0 && ["eq", "ne"].includes(op) ? (
            <select name="value" defaultValue={String(item?.value ?? options[0])}>
              {options.map((x) => (
                <option key={x} value={x}>
                  {show(f.key, x)}
                </option>
              ))}
            </select>
          ) : (
            <input
              name="value"
              required
              defaultValue={String(item?.value ?? "")}
              type={list ? "text" : f.type === "date" ? "date" : "text"}
              placeholder={
                list
                  ? t("逗号分隔", "Comma-separated")
                  : f.type === "instant"
                    ? t("含时区的时间", "Time with UTC offset")
                    : f.unit
              }
            />
          )}
        </label>
      )}
      <button className="btn primary">
        <Check size={15} />
        {item ? t("更新条件", "Update condition") : t("应用条件", "Apply condition")}
      </button>
      {cancel && (
        <button type="button" className="btn" onClick={cancel}>
          {t("取消", "Cancel")}
        </button>
      )}
      {f.note && <small>{t(...f.note)}</small>}
    </form>
  )
}
export function FilterForm({ view, subject, fields, all, update }: Tools) {
  const { t } = useLang()
  const [kind, set] = useState("field"),
    [child, link] = useState("")
  const d = view.definition || {}
  function save(item: Facts) {
    update({ definition: { ...d, where: combine(d.where, [item]) } })
  }
  const links = all.flatMap((other) =>
    other.fields
      .filter((f) => f.relation === subject.key)
      .map((f) => ({
        key: other.key + "." + f.key,
        via: f.key,
        other,
        title: t(...other.title) + " · " + t(...f.title),
      })),
  )
  const target = links.find((x) => x.key === child) || links[0]
  return (
    <>
      <div className="ex-line">
        <select
          aria-label={t("条件类型", "Condition type")}
          value={kind}
          onChange={(e) => set(e.target.value)}
        >
          <option value="field">{t("字段条件", "Compare fields")}</option>
          <option value="text">{t("原文与附件", "Search source text")}</option>
          {links.length > 0 && (
            <>
              <option value="exists">{t("存在关联业务", "Has related records")}</option>
              <option value="absent">{t("没有关联业务", "Missing related record")}</option>
            </>
          )}
          <option value="changed">{t("字段曾变更", "Changed field")}</option>
          <option value="event">{t("发生过操作", "Recorded event")}</option>
        </select>
        {["exists", "absent"].includes(kind) && target && (
          <select
            value={target.key}
            aria-label={t("关联对象", "Related object")}
            onChange={(e) => link(e.target.value)}
          >
            {links.map((x) => (
              <option key={x.key} value={x.key}>
                {x.title}
              </option>
            ))}
          </select>
        )}
        <button
          className="btn tiny"
          aria-pressed={d.mark === "exceptions"}
          onClick={() =>
            update({ definition: { ...d, mark: d.mark === "exceptions" ? "none" : "exceptions" } })
          }
        >
          {t("高亮异常", "Highlight exceptions")}
        </button>
      </div>
      {kind === "field" ? (
        <Editor fields={fields} save={save} />
      ) : kind === "text" ? (
        <form
          className="ex-form"
          onSubmit={(e) => {
            e.preventDefault()
            save({ text: new FormData(e.currentTarget).get("text") })
          }}
        >
          <label>
            {t("原文关键词", "Original contains")}
            <input name="text" required maxLength={400} />
          </label>
          <button className="btn primary">{t("在原文中查找", "Search original text")}</button>
        </form>
      ) : ["changed", "event"].includes(kind) ? (
        <form
          className="ex-form"
          key={kind}
          onSubmit={(e) => {
            e.preventDefault()
            save({ [kind]: Object.fromEntries([...new FormData(e.currentTarget)].filter(([, v]) => v)) })
          }}
        >
          {kind === "changed" ? (
            <label>
              {t("变更字段", "Changed field")}
              <select name="field">
                <Options fields={subject.fields} />
              </select>
            </label>
          ) : (
            <label>
              {t("操作代号", "Event code")}
              <input name="action" required maxLength={60} placeholder="classify" />
            </label>
          )}
          <label>
            {t("从", "From")}
            <input type="date" name="from" />
          </label>
          <label>
            {t("到", "Through")}
            <input type="date" name="until" />
          </label>
          <button className="btn primary">{t("应用条件", "Apply condition")}</button>
        </form>
      ) : (
        target && (
          <>
            <Editor
              key={target.key}
              fields={projected(target.other, all)}
              save={(where) =>
                save({ related: target.other.key, via: target.via, where, exists: kind === "exists" })
              }
            />
            <button
              className="plain link"
              onClick={() =>
                save({ related: target.other.key, via: target.via, exists: kind === "exists" })
              }
            >
              <Plus size={14} />
              {t("只检查是否存在", "Check existence only")}
            </button>
          </>
        )
      )}
    </>
  )
}

export function Chips({ view, fields, all, update }: Tools) {
  const { t, show } = useText(fields)
  const [editing, edit] = useState("")
  const d = view.definition || {}
  const terms = (Array.isArray(d.where?.all) ? d.where.all : d.where ? [d.where] : []) as Facts[]
  const eq = Object.entries(view.filters || {}).map(([field, value]) => ({ field, value, op: "eq" }))
  const conditions: Facts[] = [...eq, ...terms]
  function explain(e: Facts, scope = fields): string {
    const definition = (key: unknown) => scope.find((item) => item.key === key)
    const label = (key: unknown) => {
      const f = definition(key)
      return f ? t(...f.title) : key === "q" ? t("原文", "Text") : String(key)
    }
    if (e.text) return t("原文含 ", "Text contains ") + String(e.text)
    if (e.not) return t("排除 ", "Exclude ") + explain(e.not as Facts, scope)
    if (e.related) {
      const other = all.find((x) => x.key === e.related)
      const filter = e.where as Facts | undefined
      const clauses = filter?.all as Facts[] | undefined
      if (other?.key === "documents" && clauses?.length === 2) {
        const paper = clauses.find((v) => v.field === "kind" && v.op === "eq")
        if (paper && clauses.some((v) => v.field === "archived_reason" && v.op === "missing")) {
          return (
            (e.exists === false ? t("缺少未归档的", "No active ") : t("有未归档的", "Has active ")) +
            show("kind", paper.value)
          )
        }
      }
      return (
        (e.exists === false ? t("无", "No ") : t("有", "Has ")) +
        (other ? t(...other.title) : String(e.related)) +
        (filter ? " · " + explain(filter, other ? projected(other, all) : []) : "")
      )
    }
    if (e.all || e.any)
      return (
        "(" +
        ((e.all || e.any) as Facts[])
          .map((entry) => explain(entry, scope))
          .join(e.all ? t(" 且 ", " AND ") : t(" 或 ", " OR ")) +
        ")"
      )
    if (e.event || e.changed) {
      const entry = (e.event || e.changed) as Facts
      return [
        e.event ? t("发生", "Event") : t("变更", "Changed"),
        entry.action || label(entry.field),
        entry.from,
        entry.until,
      ]
        .filter(Boolean)
        .join(" ")
    }
    const op = String(e.op)
    const f = definition(e.field)
    const units: Record<string, string> = {
      day: t("天", "days"),
      piece: t("件", "pieces"),
      package: t("件", "packages"),
      unit: t("个", "units"),
      slot: t("个", "slots"),
    }
    const unit =
      f &&
      ["integer", "decimal"].includes(f.type) &&
      f.unit &&
      !f.unit.includes("currency") &&
      f.unit !== "%"
        ? units[f.unit] || f.unit
        : ""
    return [
      label(e.field),
      operators[op] ? t(...operators[op]) : op,
      ...(none.includes(op) ? [] : [show(String(e.field), e.value), unit]),
    ]
      .filter(Boolean)
      .join(" ")
  }
  function replace(index: number, item?: Facts) {
    const filters = { ...view.filters }
    if (index < eq.length) delete filters[eq[index].field]
    const items = terms.filter((_, i) => i !== index - eq.length)
    if (item) items.push(item)
    edit("")
    update({ filters, definition: { ...d, where: combine(undefined, items) } })
  }
  const current = conditions[Number(editing.slice(1))]
  if (!conditions.length && !d.as_of && !d.valuation && !d.mark) return null
  return (
    <>
      <div className="ex-chips">
        {conditions.map((e, i) => (
          <span key={i}>
            <button
              className="plain"
              disabled={!e.field}
              title={explain(e)}
              onClick={() => edit("c" + i)}
            >
              {explain(e)}
            </button>
            <button
              className="plain"
              aria-label={t("移除 ", "Remove ") + explain(e)}
              onClick={() => replace(i)}
            >
              <X size={13} />
            </button>
          </span>
        ))}
        {d.as_of && (
          <span>
            {t("截至 ", "As of ")}
            {d.as_of}
            <button
              className="plain"
              aria-label={t("恢复实时", "Use live data")}
              onClick={() => update({ definition: { ...d, as_of: undefined } })}
            >
              <X size={13} />
            </button>
          </span>
        )}
        {d.valuation && (
          <span>
            {d.valuation.currency} · {d.valuation.valuation_on}
            <button
              className="plain"
              aria-label={t("恢复原币", "Native currency")}
              onClick={() => update({ definition: { ...d, valuation: undefined } })}
            >
              <X size={13} />
            </button>
          </span>
        )}
        {d.mark === "exceptions" && (
          <span>
            {t("高亮异常", "Highlight exceptions")}
            <button
              className="plain"
              aria-label={t("取消异常高亮", "Clear highlights")}
              onClick={() => update({ definition: { ...d, mark: undefined } })}
            >
              <X size={13} />
            </button>
          </span>
        )}
        <button
          className="plain link"
          onClick={() => {
            edit("")
            update({
              filters: {},
              definition: {
                ...d,
                where: undefined,
                mark: undefined,
                as_of: undefined,
                valuation: undefined,
              },
            })
          }}
        >
          {t("清除筛选", "Clear filters")}
        </button>
      </div>
      {editing && current && (
        <div className="ex-edit">
          <SlidersHorizontal size={16} />
          <Editor
            key={editing}
            fields={fields}
            item={current}
            cancel={() => edit("")}
            save={(item) => replace(Number(editing.slice(1)), item)}
          />
        </div>
      )}
    </>
  )
}
