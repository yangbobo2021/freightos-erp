// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ArrowDown, ArrowUp, ChevronDown, ChevronUp, Plus, X } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { day, finance } from "../labels"
import type { Finance } from "../metrics/data"
import { metrics, useText, type Answer } from "./data"
import { FilterForm, Options, type Tools } from "./filters"

export type Menu = "filter" | "columns" | "group" | "time" | "calc"
function Columns({ view, fields, update, subject }: Tools) {
  const { t, label } = useText(fields)
  const [search, type] = useState("")
  const cols = view.columns || subject.defaults
  const shown = fields.filter((x) =>
    (x.key + " " + x.title.join(" ")).toLowerCase().includes(search.trim().toLowerCase()),
  )
  function slide(i: number, by: number) {
    const next = cols.slice()
    const k = next.splice(i, 1)[0]
    next.splice(i + by, 0, k)
    update({ columns: next })
  }
  return (
    <div className="ex-columns">
      <div>
        <div className="ex-line">
          <strong>
            {t("显示顺序", "Display order")} · {cols.length}
          </strong>
          <button className="plain link" onClick={() => update({ columns: subject.defaults })}>
            {t("恢复默认", "Default columns")}
          </button>
        </div>
        <div className="ex-order">
          {cols.map((k, i) => (
            <div key={k}>
              <span>{label(k)}</span>
              <button
                className="icon"
                disabled={i === 0}
                aria-label={t("前移 ", "Move up ") + label(k)}
                onClick={() => slide(i, -1)}
              >
                <ChevronUp />
              </button>
              <button
                className="icon"
                disabled={i === cols.length - 1}
                aria-label={t("后移 ", "Move down ") + label(k)}
                onClick={() => slide(i, 1)}
              >
                <ChevronDown />
              </button>
              <button
                className="icon"
                disabled={cols.length <= 1}
                aria-label={t("隐藏 ", "Hide ") + label(k)}
                onClick={() => update({ columns: cols.filter((c) => c !== k) })}
              >
                <X />
              </button>
            </div>
          ))}
        </div>
      </div>
      <div>
        <input
          type="search"
          placeholder={t("搜索字段或关联对象", "Find fields and related objects")}
          aria-label={t("搜索字段", "Search fields")}
          value={search}
          onChange={(e) => type(e.target.value)}
        />
        <div className="ex-checks">
          {shown.map((f) => (
            <label key={f.key} title={f.note ? t(...f.note) : f.source}>
              <input
                type="checkbox"
                checked={cols.includes(f.key)}
                disabled={cols.includes(f.key) ? cols.length === 1 : cols.length >= 64}
                onChange={(e) =>
                  update({
                    columns: e.target.checked ? [...cols, f.key] : cols.filter((k) => k !== f.key),
                  })
                }
              />
              {label(f.key)}{" "}
              {f.unit && f.unit.length < 10 && !f.unit.includes("currency") ? (
                <small>{f.unit}</small>
              ) : null}
            </label>
          ))}
        </div>
      </div>
    </div>
  )
}
function Summary({ view, fields, update }: Tools) {
  const { t, label, metric } = useText(fields)
  const group = view.group || [],
    sort = view.sort || [],
    d = view.definition || {}
  const list = d.metrics || [],
    [op, change] = useState("sum")
  const choices = fields.filter((f) => f.type !== "json")
  const avail = choices.filter((f) =>
    op === "rate"
      ? f.type === "boolean"
      : ["sum", "min", "max", "avg"].includes(op)
        ? ["integer", "decimal"].includes(f.type) && (op !== "sum" || f.unit !== "%")
        : true,
  )
  return (
    <>
      <div className="ex-form">
        <label>
          {t("按字段分组", "Group by")}
          <select
            value=""
            onChange={(e) => {
              if (e.target.value) update({ group: [...group, e.target.value] })
            }}
            disabled={group.length >= 6}
          >
            <option value="">{t("添加分组", "Add grouping")}</option>
            <Options fields={choices.filter((f) => !group.includes(f.key))} />
          </select>
        </label>
        <label>
          {t("依次排序", "Sort by")}
          <select
            value=""
            onChange={(e) => {
              if (e.target.value) update({ sort: [...sort, e.target.value] })
            }}
            disabled={sort.length >= 8}
          >
            <option value="">{t("添加排序", "Add sort key")}</option>
            <Options fields={choices.filter((f) => !sort.some((k) => k.replace(/^-/, "") === f.key))} />
          </select>
        </label>
        <label>
          {t("图表样式", "Chart type")}
          <select
            value={d.chart || "bar"}
            onChange={(e) => update({ layout: "chart", definition: { ...d, chart: e.target.value } })}
          >
            <option value="bar">{t("条形图", "Bar chart")}</option>
            <option value="line">{t("折线图", "Line chart")}</option>
            <option value="donut">{t("环形图", "Donut")}</option>
          </select>
        </label>
      </div>
      <div className="ex-chips">
        {group.map((k) => (
          <span key={k}>
            {t("分组 ", "Group ")}
            {label(k)}
            <button
              className="plain"
              aria-label={t("取消分组 ", "Ungroup ") + label(k)}
              onClick={() => update({ group: group.filter((x) => x !== k) })}
            >
              <X size={14} />
            </button>
          </span>
        ))}
        {sort.map((k) => (
          <span key={k}>
            <button
              className="plain"
              onClick={() =>
                update({
                  sort: sort.map((x) => (x !== k ? x : k.startsWith("-") ? k.slice(1) : "-" + k)),
                })
              }
            >
              {k.startsWith("-") ? <ArrowDown size={14} /> : <ArrowUp size={14} />}
              {label(k.replace(/^-/, ""))}
            </button>
            <button
              className="plain"
              aria-label={t("取消排序 ", "Remove sort ") + label(k.replace(/^-/, ""))}
              onClick={() => update({ sort: sort.filter((x) => x !== k) })}
            >
              <X size={14} />
            </button>
          </span>
        ))}
      </div>
      <form
        className="ex-form"
        onSubmit={(e) => {
          e.preventDefault()
          const k = op + ":" + new FormData(e.currentTarget).get("key")
          if (!list.includes(k)) update({ definition: { ...d, metrics: [...list, k] } })
        }}
      >
        <label>
          {t("汇总方式", "Aggregate")}
          <select value={op} onChange={(e) => change(e.target.value)}>
            {Object.entries(metrics)
              .filter(([k]) => k !== "count")
              .map(([k, pair]) => (
                <option value={k} key={k}>
                  {t(...pair)}
                </option>
              ))}
          </select>
        </label>
        <label>
          {t("指标字段", "Metric field")}
          <select key={op} name="key">
            <Options fields={avail} />
          </select>
        </label>
        <button className="btn" disabled={!avail.length || list.length >= 16}>
          <Plus size={14} />
          {t("添加指标", "Add metric")}
        </button>
      </form>
      <div className="ex-chips">
        {list
          .filter((k) => k !== "count")
          .map((k) => (
            <span key={k}>
              {metric(k)}
              <button
                className="plain"
                aria-label={t("移除 ", "Remove ") + metric(k)}
                onClick={() => update({ definition: { ...d, metrics: list.filter((x) => x !== k) } })}
              >
                <X size={14} />
              </button>
            </span>
          ))}
      </div>
    </>
  )
}
function Time({ view, update, subject }: Tools) {
  const { t } = useLang(),
    { workspace } = useApp()
  const d = view.definition || {},
    fx = d.valuation
  const [when, set] = useState(fx?.valuation_on || day()),
    [id, choose] = useState(fx?.sheet)
  const allow =
    (finance.includes(workspace.role) || workspace.role === "auditor") &&
    ["shipments", "charges", "tasks", "documents", "cargo", "legs", "containers", "payments"].includes(
      subject.key,
    )
  const rates = useQuery<Finance>(when && allow ? "explore?valuation_on=" + when : null)
  const rate = rates.data?.choices.find((x) => x.id === id) || rates.data?.choices[0]
  return (
    <>
      <form
        className="ex-form"
        onSubmit={(e) => {
          e.preventDefault()
          const as_of = String(new FormData(e.currentTarget).get("at"))
          update({ definition: { ...d, as_of, valuation: undefined, mark: undefined } })
        }}
      >
        <label>
          {t("截至机构当地日末", "As of local end of day")}
          <input type="date" name="at" defaultValue={d.as_of?.slice(0, 10)} max={day()} required />
        </label>
        <button className="btn">{t("重建历史", "Reconstruct")}</button>
        {d.as_of && (
          <button
            className="btn"
            type="button"
            onClick={() => update({ definition: { ...d, as_of: undefined } })}
          >
            {t("切回实时", "Return to live")}
          </button>
        )}
        <small>
          {t(
            "历史查询读取留存版本。请先移除实时入账和运输计划指标。",
            "Historical queries use retained revisions. Remove live ledger and schedule metrics first.",
          )}
        </small>
      </form>
      {allow && !d.as_of && (
        <form
          className="ex-form"
          onSubmit={(e) => {
            e.preventDefault()
            const f = new FormData(e.currentTarget)
            update({
              definition: {
                ...d,
                valuation: {
                  sheet: Number(f.get("sheet")),
                  currency: String(f.get("currency")),
                  valuation_on: when,
                },
              },
            })
          }}
        >
          <label>
            {t("估值日", "Valuation date")}
            <input type="date" required value={when} onChange={(e) => set(e.target.value)} />
          </label>
          {rate && (
            <>
              <label>
                {t("核准汇率表", "Approved rate sheet")}
                <select name="sheet" value={rate.id} onChange={(e) => choose(Number(e.target.value))}>
                  {rates.data!.choices.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.number + " · " + x.series + " " + x.edition}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("折算至", "Convert to")}
                <select key={rate.id} name="currency" defaultValue={fx?.currency || rate.base}>
                  {rate.units.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              </label>
              <button className="btn primary">{t("折算单票毛利", "Convert shipment P&L")}</button>
            </>
          )}
          <small>
            {rates.error ||
              (!rate && !rates.loading
                ? t("当日没有可用的复核汇率表。", "No approved rates for this date.")
                : t(
                    "只折算单票损益指标，明细保留原币。",
                    "Only shipment P&L measures are converted. Line items stay in native currency.",
                  ))}
          </small>
        </form>
      )}
    </>
  )
}
function Calculation({ view, fields, update }: Tools) {
  const { t, label } = useText(fields)
  const d = view.definition || {},
    items = d.calculations || [],
    numbers = fields.filter((f) => ["decimal", "integer"].includes(f.type))
  return (
    <>
      <form
        className="ex-form"
        onSubmit={(e) => {
          e.preventDefault()
          const data = new FormData(e.currentTarget),
            key = "calc_" + crypto.randomUUID().replaceAll("-", "")
          const calc = {
            key,
            title: String(data.get("name")),
            left: String(data.get("left")),
            right: String(data.get("right")),
            op: String(data.get("op")),
          }
          update({
            columns: [...(view.columns || []), key],
            definition: { ...d, calculations: [...items, calc] },
          })
        }}
      >
        <label>
          {t("计算列名称", "Calculated column")}
          <input name="name" maxLength={90} required />
        </label>
        <label>
          {t("左侧字段", "Left field")}
          <select name="left">
            <Options fields={numbers} />
          </select>
        </label>
        <label>
          {t("运算", "Operation")}
          <select name="op">
            <option value="subtract">{t("相减", "Subtract")}</option>
            <option value="add">{t("相加", "Add")}</option>
            <option value="ratio">{t("占比", "Ratio")}</option>
            <option value="change_pct">{t("相对变化率", "Change in %")}</option>
            <option value="multiply">{t("相乘", "Multiply")}</option>
          </select>
        </label>
        <label>
          {t("右侧字段", "Right field")}
          <select name="right">
            <Options fields={numbers} />
          </select>
        </label>
        <button className="btn" disabled={!numbers.length || items.length >= 12}>
          <Plus size={14} />
          {t("加入表格", "Add column")}
        </button>
      </form>
      {items.map((x) => (
        <div className="ex-line" key={x.key}>
          {x.title} · {label(x.left)}{" "}
          {
            (
              { add: "+", subtract: "−", multiply: "×", ratio: "÷", change_pct: "Δ%" } as Record<
                string,
                string
              >
            )[x.op]
          }{" "}
          {label(x.right)}
          <button
            className="icon"
            aria-label={t("移除 ", "Remove ") + x.title}
            onClick={() =>
              update({
                columns: view.columns?.filter((k) => k !== x.key),
                definition: { ...d, calculations: items.filter((c) => c !== x) },
              })
            }
          >
            <X />
          </button>
        </div>
      ))}
    </>
  )
}

export function Controls({
  mode,
  close,
  result,
  ...props
}: Tools & { mode: Menu; close: () => void; result?: Answer }) {
  const { t } = useLang()
  const bodies = { filter: FilterForm, columns: Columns, group: Summary, time: Time, calc: Calculation }
  const Body = bodies[mode]
  return (
    <section className="ex-controls">
      <button className="icon ex-close" onClick={close} aria-label={t("收起配置", "Close controls")}>
        <X />
      </button>
      <Body
        {...props}
        view={{
          ...props.view,
          columns: props.view.columns || result?.columns || props.subject.defaults,
        }}
      />
    </section>
  )
}
