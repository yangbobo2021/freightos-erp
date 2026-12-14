// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { AlertTriangle, Check, RotateCcw } from "lucide-react"
import { useLang } from "../api"
import { timestamp } from "../labels"
import { Flag } from "../ui"
import { type Inspection, type Sheet, type Cargo, title } from "./data"

const bandFields = ["buy", "sell", "higher"]
const pending = (key: string) => !key || key.endsWith("@")
const repeated = (keys: string[], key: string) =>
  key && key !== "skip" && keys.indexOf(key) !== keys.lastIndexOf(key)

function Column({
  sheet,
  index,
  fields,
  wide,
  set,
}: {
  sheet: Sheet
  index: number
  fields: string[]
  wide: boolean
  set: (next: string) => void
}) {
  const { t } = useLang(),
    value = fields[index]
  const [base, kg] = value.split("@")
  const band = kg !== undefined
  const number = "#" + (index + 1),
    heading = sheet.titles[index] || t("无列名", "Untitled")
  const more = band || wide
  const issue = pending(value) || repeated(fields, value)
  return (
    <div className={"rf-column" + (issue ? " unresolved" : value === "skip" ? " ignored" : "")}>
      <span className="rf-ordinal">{number}</span>
      <div>
        <b>{heading}</b>
        <small>{sheet.samples[index] || "—"}</small>
      </div>
      <div className="rf-map-select">
        <select
          aria-label={t("列用途 ", "Map column ") + number + " " + heading}
          value={band ? base + "@" : value}
          onChange={(e) => set(e.target.value + (e.target.value.endsWith("@") ? kg || "" : ""))}
        >
          <option value="">{t("请选择用途", "Choose field")}</option>
          {sheet.choices.map((c) => (
            <option key={c.key} value={c.key}>
              {t(c.zh, c.en)}
              {c.required ? " *" : ""}
            </option>
          ))}
          {more && (
            <optgroup label={t("按公斤分档", "Weight breaks")}>
              {bandFields.map((k) => (
                <option key={k} value={k + "@"}>
                  {t("重量档 · ", "Break · ") + title(t, k)}
                </option>
              ))}
            </optgroup>
          )}
          <option value="skip">{t("忽略此列", "Skip this column")}</option>
        </select>
        {band && (
          <label className="rf-break">
            <input
              aria-label={t("起算公斤 ", "From kg ") + number}
              type="number"
              step="0.001"
              min="0.001"
              max="9999999999.999"
              inputMode="decimal"
              value={kg}
              placeholder="45"
              required
              onChange={(e) => set(base + "@" + e.target.value)}
            />
            kg
          </label>
        )}
        {!!repeated(fields, value) && <small>{t("用途重复", "Duplicate field")}</small>}
      </div>
    </div>
  )
}
function Trial({ value, set }: { value: Cargo; set: (next: Cargo) => void }) {
  const { t } = useLang()
  return (
    <div className="rf-cargo">
      <div>
        <h3>{t("试算货量", "Test shipment")}</h3>
        <p className="hint">{t("可选，仅试算主运费。", "Optional. Freight only.")}</p>
      </div>
      {(["quantity", "weight", "volume"] as const).map((k) => (
        <label key={k}>
          {title(t, k)}
          <input
            type="number"
            min={k === "quantity" ? 1 : k === "volume" ? 0 : 0.001}
            step={k === "quantity" ? 1 : "0.001"}
            max={k === "quantity" ? 999 : k === "weight" ? 9999999999.999 : 99999999.999}
            inputMode={k === "quantity" ? "numeric" : "decimal"}
            value={value[k] ?? ""}
            placeholder="—"
            onChange={(e) => set({ ...value, [k]: e.target.value || undefined })}
          />
        </label>
      ))}
    </div>
  )
}

export function Mapping({
  scan,
  selection,
  change,
  headers,
  cargo,
  setCargo,
}: {
  scan: Inspection
  selection: string[][]
  change: (next: string[][]) => void
  headers: (next: number[]) => void
  cargo: Cargo
  setCargo: (next: Cargo) => void
}) {
  const { t } = useLang(),
    [tab, select] = useState(0),
    [trouble, filter] = useState(false)
  const { tabs, previous } = scan,
    sheet = tabs[tab],
    fields = selection[tab]
  const needs = (n: number) => selection[n].filter((k) => pending(k) || repeated(selection[n], k)).length
  const missing = sheet.choices.filter((c) => c.required && !fields.includes(c.key))
  const suspect = needs(tab)
  const all = sheet.titles.map((_, i) => i)
  const shown =
    trouble && suspect ? all.filter((n) => pending(fields[n]) || repeated(fields, fields[n])) : all
  return (
    <>
      <Trial value={cargo} set={setCargo} />
      {previous && (
        <section className="rf-history-match">
          <div>
            <strong>{t("相同表头的上次导入", "Last import with matching headers")}</strong>
            <p>
              {previous.filename} · {timestamp(previous.created_at)}
            </p>
          </div>
          <button
            className="btn"
            type="button"
            onClick={() => {
              change(previous.fields)
              filter(false)
            }}
          >
            {t("沿用上次列对应", "Reuse mappings")}
          </button>
        </section>
      )}
      <div className="rf-controls">
        <div className="rf-switch">
          {tabs.map((item, n) => (
            <button
              type="button"
              className={"btn" + (tab === n ? " chosen" : "")}
              aria-pressed={tab === n}
              key={n}
              onClick={() => {
                select(n)
                filter(false)
              }}
            >
              {needs(n) ? <AlertTriangle size={14} /> : <Check size={14} />}
              {n ? t("重量档", "Breaks") : t("主表", "Rates")} · {item.size}
            </button>
          ))}
        </div>
        <button
          className="link"
          type="button"
          onClick={() => {
            change(tabs.map((s) => s.fields))
            filter(false)
          }}
        >
          <RotateCcw size={14} /> {t("恢复识别结果", "Reset to suggestions")}
        </button>
      </div>
      <div className="rf-head-select">
        <label>
          {t("表头行", "Header row")} · {sheet.name}
          <select
            aria-label={t("表头行", "Header row")}
            value={sheet.header}
            onChange={(e) => {
              headers(tabs.map((s, n) => (n === tab ? Number(e.target.value) : s.header)))
              filter(false)
            }}
          >
            {sheet.candidates.map(({ row, label }) => (
              <option key={row} value={row}>
                #{row}　{label || t("空行", "Blank")}
              </option>
            ))}
          </select>
        </label>
        <p className="hint">
          {t(
            "从第 " + (sheet.header + 1) + " 行开始读取。星号表示必填列。",
            "Data starts at row " + (sheet.header + 1) + ". Asterisks mark required fields.",
          )}
        </p>
      </div>
      {missing.length > 0 && (
        <Flag>
          {t("还需指定以下列。", "Assign these required fields. ")}
          {missing.map((c) => t(c.zh, c.en)).join(" · ")}
        </Flag>
      )}
      <div className="rf-map">
        <div className="rf-controls">
          <span>
            {t("原列名与样例", "Heading and sample")} · {fields.length}
          </span>
          {suspect > 0 ? (
            <button
              type="button"
              aria-pressed={trouble}
              className="link"
              onClick={() => filter(!trouble)}
            >
              {trouble ? t("显示全部", "Show all") : t("只看待核对 ", "Review only ") + suspect}
            </button>
          ) : (
            <span>
              {t("已对应", "Mapped")} {fields.filter((x) => x !== "skip").length} ·{" "}
              {t("已忽略", "Skipped")} {fields.filter((x) => x === "skip").length}
            </span>
          )}
        </div>
        {shown.map((i) => (
          <Column
            key={i}
            sheet={sheet}
            index={i}
            fields={fields}
            wide={tabs.length === 1}
            set={(v) =>
              change(
                selection.map((group, n) =>
                  n === tab ? group.map((k, j) => (i === j ? v : k)) : group,
                ),
              )
            }
          />
        ))}
      </div>
      <p className="hint">
        {tabs.length === 1
          ? t(
              "可增加多组 Buy +45kg、Sell +45kg、Higher +45kg 列。未提供进档条件的档位只按实际计费重量使用。",
              "Add columns such as Buy +45kg, Sell +45kg and Higher +45kg. Without a higher-break flag, the break requires the actual billable weight.",
            )
          : t(
              "主表和重量档表按价目编号配对，同一编号的起算公斤须递增，每档明确是否允许进档。",
              "Both sheets use the line ID. Use increasing thresholds per line and specify the as-weight rule on every break.",
            )}
      </p>
    </>
  )
}
