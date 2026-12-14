// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, type Ref } from "react"
import { BookOpenCheck, ChevronDown, ScanText, Check } from "lucide-react"
import { useLang } from "../api"
import { fields, timestamp, type T } from "../labels"
import { describe, fieldLabel } from "../movement"
import { Flag } from "../ui"
import {
  type ScanMap,
  type Scan,
  type Mark,
  type RecordOfScan,
  type ValueMap,
  type compare,
  spot,
} from "./data"
import "./scan.css"
const title = (t: T, mode: string, key: string) =>
  fieldLabel(t, mode, key) || (fields[key] ? t(...fields[key]) : key)
export function Overview({ data }: { data: ScanMap }) {
  const { t } = useLang()
  return (
    <div className="scan-summary">
      <small>
        <ScanText size={15} /> {data.engine === "vision" ? "Apple Vision" : "Tesseract"} ·{" "}
        {t(
          "已读 " + data.scanned + " / " + data.pages + " 页",
          "Read " + data.scanned + " / " + data.pages + " pages",
        )}
      </small>
      {data.truncated && (
        <Flag danger>
          {t("仅读取部分内容，请核对整份原件。", "Partial reading. Check the entire original.")}
        </Flag>
      )}
      {data.blank.length > 0 && (
        <Flag danger>
          {t("这些页未读到文字，请核对原件。", "No text on these pages. Check the original.")}{" "}
          {data.blank.join(", ")}
        </Flag>
      )}
      {data.uncertain.length > 0 && (
        <small className="scan-care">
          {t(
            "有 " + data.uncertain.length + " 行需重点核实，已在原文标出。",
            data.uncertain.length + " lines need extra attention. See the highlighted text.",
          )}
        </small>
      )}
    </div>
  )
}

export function Lines({
  text,
  data,
  marked,
  panel,
  className,
}: {
  text: string
  data?: ScanMap
  marked?: number | null
  panel: Ref<HTMLDivElement>
  className: string
}) {
  const { t } = useLang()
  const weak = new Set(data?.uncertain)
  return (
    <div className={className + (data ? " scan-text" : "")} ref={panel} tabIndex={0}>
      {text.split("\n").map((s, i) => {
        const pos = data?.positions[i]
        return (
          <div
            key={i}
            className={(marked === i + 1 ? "marked" : "") + (weak.has(i + 1) ? " needs-check" : "")}
          >
            <small title={pos ? spot(t, pos) : String(i + 1)}>
              {pos ? pos.page + " · " + pos.offset : i + 1}
            </small>
            <span>
              {s}
              {pos?.clipped ? "…" : ""}
              {weak.has(i + 1) && <em>{t("核对", "Check")}</em>}
            </span>
          </div>
        )
      })}
    </div>
  )
}

export function Originals({
  scans,
  mark,
  focus,
}: {
  scans: Scan[]
  mark?: Mark
  focus: (m: Mark) => void
}) {
  const { t } = useLang()
  const ref = useRef<HTMLDivElement>(null)
  const active = scans.find((s) => s.proposal === mark?.proposal) || scans[0]
  useEffect(() => {
    const highlighted = ref.current?.querySelector<HTMLElement>(".marked")
    if (!ref.current) return
    if (!highlighted) {
      ref.current.scrollTop = 0
      return
    }
    highlighted.scrollIntoView({ block: "center" })
  }, [mark])
  return (
    <div className="scan-originals">
      {scans.length > 1 ? (
        <label>
          {t("已读附件", "Scanned attachments")}
          <select
            value={active.proposal}
            onChange={(e) => focus({ proposal: Number(e.target.value), line: 0 })}
          >
            {scans.map((s, i) => (
              <option key={s.proposal} value={s.proposal}>
                {i + 1} · {s.name}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <strong>{active.name}</strong>
      )}
      <Overview data={active} />
      <small>{t("页码 · 行号", "Page · line")}</small>
      <Lines text={active.text} data={active} marked={mark?.line} panel={ref} className="scan-lines" />
    </div>
  )
}

type Props = {
  comparison: ReturnType<typeof compare>
  values: ValueMap
  disabled: boolean
  highlight: (mark: Mark) => void
  apply: (fields: ValueMap) => void
  pick: (key: string, value: string) => void
}
export function Options({ comparison, values, disabled, highlight, apply, pick }: Props) {
  const { t } = useLang()
  const { safe, options, disputed, pending } = comparison
  const entries = Object.entries(options).sort(
    ([a], [b]) => Number(disputed.has(b)) - Number(disputed.has(a)),
  )
  return (
    <section className="suggestions scan-options">
      <h3>
        <ScanText size={16} /> {t("扫描候选", "Scan suggestions")} · {entries.length}
      </h3>
      {entries.length ? (
        <small>
          {t(
            "批量填入只补空白。不同读数、需重点核对的行和未读完整的来源请逐项选择。",
            "Apply fills blanks only. Review conflicting, uncertain or partial readings individually.",
          )}
        </small>
      ) : (
        <p>
          {t(
            "未找到可用字段，请对照已读文字人工填写。",
            "No fields found. Use the text to fill the form manually.",
          )}
        </p>
      )}
      {Object.keys(safe).length > 0 && (
        <button type="button" disabled={disabled} className="btn ai" onClick={() => apply(safe)}>
          {t("将建议填入表单", "Apply suggestions")}
        </button>
      )}
      {entries.map(([key, items]) => {
        const label = title(t, values.mode, key)
        const value = values[key] || ""
        const conflict = disputed.has(key)
        return (
          <div key={key} className="scan-item">
            <div>
              <strong>{label}</strong>
              {conflict && <small className="scan-care">{t("来源有差异", "Different readings")}</small>}
            </div>
            {items.map((r, i) => {
              const selected = value === r.value && !pending.has(key)
              return (
                <div className="scan-option" key={i}>
                  <div>
                    <b>{describe(t, key, r.value)}</b>
                    <small>
                      {r.scan.name} · {spot(t, r)}
                    </small>
                    <small>{r.fragment}</small>
                    {r.uncertain && (
                      <small className="scan-care">
                        {t("请对照原件核实", "Check against original")}
                      </small>
                    )}
                    {r.assumed && (
                      <small className="scan-care">
                        {t("按默认单位 ", "Assumed unit ") + r.assumed}
                      </small>
                    )}
                    {r.truncated && (
                      <small className="scan-care">
                        {t("还有其他读数，请检查完整原件", "More readings in the original")}
                      </small>
                    )}
                  </div>
                  <div className="actions">
                    <button
                      className="plain link"
                      type="button"
                      onClick={() => highlight({ proposal: r.scan.proposal, line: r.line })}
                    >
                      {t("定位", "Locate")}
                    </button>
                    <button
                      className={"btn tiny" + (selected ? " scan-selected" : "")}
                      type="button"
                      disabled={disabled}
                      aria-pressed={selected}
                      aria-label={t("采用", "Use ") + label + " " + r.value}
                      onClick={() => pick(key, r.value)}
                    >
                      {selected ? (
                        <>
                          <Check size={13} />
                          {t("已取值", "Selected")}
                        </>
                      ) : (
                        t("采用", "Use")
                      )}
                    </button>
                  </div>
                </div>
              )
            })}
            {value && (
              <div className="scan-current">
                <small>
                  {t("表单", "Input")} · {describe(t, key, value)}
                </small>
                {pending.has(key) ? (
                  <button
                    type="button"
                    disabled={disabled}
                    className="plain link"
                    onClick={() => pick(key, value)}
                  >
                    {t("确认当前值", "Confirm current value")}
                  </button>
                ) : conflict ? (
                  <small className="accent">{t("已核对", "Checked")}</small>
                ) : null}
              </div>
            )}
          </div>
        )
      })}
    </section>
  )
}
export function Record({ report }: { report: RecordOfScan }) {
  const { t } = useLang()
  return (
    <details className="scan-trace">
      <summary>
        <BookOpenCheck size={17} /> {t("扫描复核依据", "Scan review evidence")} · {report.sources.length}{" "}
        <ChevronDown size={14} />
      </summary>
      <small>{timestamp(report.at)}</small>
      {report.sources.map((doc) => (
        <div key={doc.proposal}>
          <strong>{doc.filename}</strong>
          <small title={doc.checksum}>SHA-256 · {doc.checksum.slice(0, 16)}…</small>
          {Object.entries(doc.readings).map(([key, rows]) => {
            const decision = doc.decisions[key]
            return (
              <div className="scan-saved" key={key}>
                <b>{title(t, report.fields.mode, key)}</b>
                <div>
                  {rows.map((r) => (
                    <small key={r.line + "-" + r.value}>
                      {describe(t, key, r.value)} · {spot(t, r)} {r.uncertain && t("需核对", "Check")}
                    </small>
                  ))}
                  <span>
                    {decision.state === "omitted"
                      ? t("未采用", "Omitted")
                      : decision.state === "accepted"
                        ? t("已采用", "Accepted")
                        : t("已调整", "Changed")}
                    {report.fields[key] && " · " + describe(t, key, report.fields[key])}
                  </span>
                </div>
              </div>
            )
          })}
        </div>
      ))}
    </details>
  )
}
