// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { AlertTriangle, ChevronDown } from "lucide-react"
import { useLang } from "../api"
import { money, type T } from "../labels"
import { bases, categories, directions, icons, modes, nameOf } from "../movement"
import { BandList, WeightApplied, amount, milli } from "../prices"
import { Empty, Pager } from "../ui"
import { type Line, type Terms, type Review, type Warning, title, skipped } from "./data"

function note(t: T, warning: Warning) {
  switch (warning.code) {
    case "inverted":
      return t("有卖价或最低收费低于买价", "A sell rate or minimum is below cost")
    case "loss":
      return t("本票试算亏损", "Loss on this trial")
    case "expired":
      return t("已过有效期", "Validity has ended")
    case "no_higher":
      return t(
        "部分档位未填写进档条件，按不允许进档计算",
        "Unspecified as-weight rules use actual breaks only",
      )
    case "default_mode":
      return t("未指定方式，采用海运", "Mode defaults to ocean")
    case "default_basis":
      return t("未指定计费方式，按运输单元", "Basis defaults to per unit")
    case "overlap":
      return (
        t(
          "有效期有 " + warning.count + " 处重叠",
          "Validity overlaps " + warning.count + (warning.count === 1 ? " other rate" : " other rates"),
        ) +
        " · " +
        warning.examples
          ?.map((v) =>
            "row" in v
              ? t("本表第 " + v.row + " 行", "Row " + v.row)
              : v.number + " v" + v.version + (v.active ? "" : t(" 已停用", " inactive")),
          )
          .join(" / ")
      )
  }
}
function Conditions({ value: v }: { value: Terms }) {
  const { t } = useLang()
  return (
    <>
      <div className="rf-terms">
        <span>
          {nameOf(t, modes, v.mode)} · {nameOf(t, directions, v.direction)} ·{" "}
          {nameOf(t, categories, v.category)} · {v.equipment}
        </span>
        <span>
          {v.valid_from} – {v.valid_until} · {v.transit_days}
          {t(" 天", " days")} · {v.active ? t("启用", "Active") : t("停用", "Inactive")}
        </span>
        <span>
          {nameOf(t, bases, v.basis)}
          {v.basis === "chargeable" && " · " + t("除数 ", "Divisor ") + v.divisor}
          {!["unit", "job"].includes(v.basis) &&
            " · " + t("进位 ", "Round up to ") + Number(v.increment)}
        </span>
        <span>
          {t("最低买价", "Buy minimum")} {money(v.minimum_buy, v.currency)} ·{" "}
          {t("最低卖价", "Sell minimum")} {money(v.minimum_sell, v.currency)}
        </span>
      </div>
      {v.notes && <p className="hint">{v.notes}</p>}
      {!!v.breaks.length && <BandList bands={v.breaks} currency={v.currency} />}
    </>
  )
}
const lookups = { mode: modes, direction: directions, category: categories, basis: bases }
function revised(t: T, key: keyof Terms, v: Terms) {
  const raw = v[key]
  if (key === "breaks")
    return v.breaks.length ? <BandList bands={v.breaks} currency={v.currency} /> : "—"
  if (key in lookups) return nameOf(t, lookups[key as keyof typeof lookups], String(raw))
  if (typeof raw === "boolean") return raw ? t("启用", "Active") : t("停用", "Inactive")
  return String(raw || "—")
}
function Difference({ before, after, version }: { before: Terms; after: Terms; version: number }) {
  const { t } = useLang()
  const keys = (Object.keys(before) as (keyof Terms)[]).filter(
    (k) => JSON.stringify(before[k]) !== JSON.stringify(after[k]),
  )
  return (
    <section className="rf-revised">
      <b>
        {t("后来修订", "Revised")} · v{version}
      </b>
      {keys.length ? (
        <div className="rf-difference">
          <span>{t("项目", "Field")}</span>
          <span>{t("导入时", "Imported")}</span>
          <span>{t("现值", "Current")}</span>
          {keys.map((k) => (
            <div className="rf-compare" key={k}>
              <b>{title(t, k)}</b>
              <div>{revised(t, k, before)}</div>
              <div>{revised(t, k, after)}</div>
            </div>
          ))}
        </div>
      ) : (
        <p>{t("当前价格和适用条件与原表一致。", "The current terms match the original.")}</p>
      )}
    </section>
  )
}
const missing: Record<string, [string, string]> = {
  quantity: ["缺少单元数量", "Units required"],
  weight: ["缺少毛重", "Gross weight required"],
  volume: ["缺少可用体积", "Volume required"],
  range: ["试算超出金额范围", "Trial exceeds the amount limit"],
}

function PriceLine({ line, initial, close }: { line: Line; initial: boolean; close?: () => void }) {
  const { t } = useLang()
  const [open, view] = useState(initial)
  const { values: v, trial, warnings } = line,
    Icon = icons[v.mode]
  const cost = trial && !("missing" in trial) ? trial : null
  const margin = cost ? milli(cost.sell) - milli(cost.buy) : 0n
  return (
    <section className={"rf-line" + (open ? " expanded" : "")}>
      <button className="rf-summary" type="button" aria-expanded={open} onClick={() => view(!open)}>
        <span className="rf-ordinal">#{line.row}</span>
        <span className="rf-route">
          <strong>
            <Icon size={15} />
            {v.origin} → {v.destination}
          </strong>
          <small>
            {v.carrier} · {line.reference || v.equipment}
          </small>
        </span>
        <span>
          <strong>
            {v.currency} {money(v.buy, v.currency)} / {money(v.sell, v.currency)}
          </strong>
          <small>
            {t("基础买卖价", "Base buy / sell")} · {nameOf(t, bases, v.basis)}
            {v.breaks.length
              ? " · " + v.breaks.length + t(" 档", v.breaks.length === 1 ? " break" : " breaks")
              : ""}
          </small>
        </span>
        <span>
          {cost ? (
            <>
              <strong className={margin < 0n ? "negative" : "accent"}>
                {v.currency} {money(amount(margin), v.currency)}
              </strong>
              <small>{t("试算毛利", "Trial margin")}</small>
            </>
          ) : (
            <small>
              {trial && "missing" in trial ? t(...missing[trial.missing]) : line.number || v.valid_until}
            </small>
          )}
        </span>
        <span className="rf-symbols">
          {!!warnings.length && <AlertTriangle size={15} />} {line.current && <b>v{line.version}</b>}
          <ChevronDown size={16} />
        </span>
      </button>
      {open && (
        <div className="rf-inside">
          {warnings.length > 0 && (
            <div className="rf-warnings">
              {warnings.map((w) => (
                <span key={w.code}>
                  <AlertTriangle size={14} />
                  {note(t, w)}
                </span>
              ))}
            </div>
          )}
          {cost && (
            <div className="rf-total">
              <span>
                {t("计费量", "Billable")} <strong>{Number(cost.units)}</strong>
              </span>
              <span>
                {t("采购", "Buy")}{" "}
                <strong>
                  {v.currency} {money(cost.buy, v.currency)}
                </strong>
              </span>
              <span>
                {t("销售", "Sell")}{" "}
                <strong>
                  {v.currency} {money(cost.sell, v.currency)}
                </strong>
              </span>
            </div>
          )}
          {cost && <WeightApplied data={cost.rated} currency={cost.currency} />}
          <Conditions value={v} />
          {!!line.tiers.length && (
            <p className="hint">
              {t("明细表原行号", "Break sheet rows")} · {line.tiers.join(", ")}
            </p>
          )}
          {line.current && <Difference before={v} after={line.current} version={line.version!} />}
          {line.rate && (
            <div>
              <Link className="link" to={"/rates/" + line.rate} onClick={close}>
                {t("查看运价 ", "Open rate ") + line.number} →
              </Link>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
function needsCheck(line: Line) {
  return line.warnings.length > 0 || !!(line.trial && "missing" in line.trial)
}

export function Summary({ data, history = false }: { data: Review; history?: boolean }) {
  const { t } = useLang(),
    { trial, lines } = data
  const omitted = skipped(data.layout.tabs)
  const checked = lines.filter(needsCheck).length
  const volume = Object.entries(trial)
    .map(([k, v]) => title(t, k) + " " + Number(v))
    .join(" · ")
  return (
    <div className="rf-review-summary">
      <div className="rf-tally">
        <div>
          <small>{t("主表记录", "Source rows")}</small>
          <b>{data.count}</b>
        </div>
        <div>
          <small>{t("分档运价", "Tiered rates")}</small>
          <b>{lines.filter((l) => l.values.breaks.length).length}</b>
        </div>
        <div>
          <small>{t("试算成功", "Rated")}</small>
          <b>{volume ? lines.filter((l) => l.trial && "buy" in l.trial).length : "—"}</b>
        </div>
        <div>
          <small>{history ? t("已修订", "Revised") : t("附有提示", "With notices")}</small>
          <b>{history ? lines.filter((l) => l.current).length : checked}</b>
        </div>
      </div>
      {volume && (
        <p>
          {t("主运费试算", "Trial freight")} · {volume}
        </p>
      )}
      {omitted.length > 0 && (
        <p className="rf-warnings">
          {t("忽略列", "Skipped columns")} · {omitted.join(" / ")}
        </p>
      )}
    </div>
  )
}
export function Lines({ data, focus, close }: { data: Review; focus?: number; close?: () => void }) {
  const { t } = useLang(),
    [q, term] = useState(""),
    [page, go] = useState(1),
    [filter, choose] = useState(focus ? "row" : "all")
  const matches = data.lines.filter((x) => {
    if (filter === "row") return x.row === focus
    if ((filter === "warn" && !needsCheck(x)) || (filter === "changed" && !x.current)) return false
    const v = x.values
    return [
      x.number,
      x.reference,
      "#" + x.row,
      v.origin,
      v.destination,
      v.equipment,
      v.currency,
      v.carrier,
    ]
      .join(" ")
      .toLowerCase()
      .includes(q.trim().toLowerCase())
  })
  const limit = 10
  return (
    <>
      {data.lines.length > 1 && (
        <div className="rf-filter">
          <input
            type="search"
            placeholder={t("查地点、承运人、编号或 #行号", "Find lane, carrier, ID or #row")}
            aria-label={t("查找运价行", "Find rate lines")}
            value={q}
            onChange={(e) => {
              term(e.target.value)
              if (filter === "row") choose("all")
              go(1)
            }}
          />
          <select
            aria-label={t("筛选运价行", "Filter rate lines")}
            value={filter}
            onChange={(e) => {
              choose(e.target.value)
              go(1)
              term("")
            }}
          >
            <option value="all">{t("全部有效行", "All valid rows")}</option>
            <option value="warn">{t("仅附有提示", "Notices only")}</option>
            {close && <option value="changed">{t("仅已修订", "Revised only")}</option>}
            {focus && <option value="row">{t("原表第 " + focus + " 行", "Source row " + focus)}</option>}
          </select>
        </div>
      )}
      <div className="rf-results" key={filter + page + q}>
        {!matches.length && <Empty>{t("没有符合条件的运价。", "No matching rates.")}</Empty>}
        {matches.slice((page - 1) * limit, page * limit).map((l, i) => (
          <PriceLine key={l.row} line={l} initial={i === 0} close={close} />
        ))}
      </div>
      {matches.length > limit && <Pager page={page} onPage={go} total={matches.length} limit={limit} />}
    </>
  )
}
