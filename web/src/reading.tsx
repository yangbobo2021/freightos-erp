// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { SourceValue, ProviderCheck, TableNote } from "./types"
import { useLang } from "./api"
import type { T } from "./labels"
import { fields } from "./labels"
import { describe, fieldLabel } from "./movement"
import "./reading.css"

export function sourceLabel(t: T, v: SourceValue) {
  const label =
    v.source === "body"
      ? t("正文", "Body")
      : v.source === "subject"
        ? t("主题", "Subject")
        : v.source === "mail"
          ? t("邮件", "Email")
          : v.source === "previous"
            ? t("补件前", "Prior value")
            : v.source === "paste"
              ? t("粘贴原文", "Pasted text")
              : v.source
  return v.edition ? t("补件 ", "Reply ") + v.edition + " · " + label : label
}

export function SourceLine({ item: v }: { item: SourceValue }) {
  const { t } = useLang()
  if (!v.fragment && !v.truncated && !v.assumed) return null
  const line = v.line || v.preview_line
  return (
    <small className="reading-snip">
      {v.preview_line && t("预览 ", "Preview ")}
      {line && (
        <b>
          {t("第 ", "Line ")}
          {line}
          {t(" 行", "")} ·{" "}
        </b>
      )}
      {v.fragment}
      {v.assumed && (
        <strong>
          {t("未写单位，默认 ", "Unit omitted, default ")}
          {v.assumed}
        </strong>
      )}
      {v.truncated && (
        <strong>
          {t("还有其他取值，请查看完整原件。", "More values in the full source. Review the original.")}
        </strong>
      )}
    </small>
  )
}

export function ReadingDetails({ options }: { options?: SourceValue[] }) {
  const { t } = useLang()
  if (!options?.some((x) => x.fragment || x.truncated)) return null
  return (
    <details className="reading-details">
      <summary>
        {t("原文依据", "Source text")} · {options.length}
        {options.some((x) => x.assumed) && <strong>{t("核实单位", "Verify unit")}</strong>}
      </summary>
      {options.map((v, i) => (
        <div key={i}>
          {sourceLabel(t, v)} · {v.value}
          <SourceLine item={v} />
        </div>
      ))}
    </details>
  )
}

type Props = {
  keys?: string[]
  proof?: Record<string, SourceValue[]>
  values: Record<string, string>
  change?: (next: Record<string, string>) => void
}
export function ReadingChoices({ keys, proof, values, change }: Props) {
  const { t } = useLang()
  if (!keys?.length || !proof) return null
  return (
    <div className="reading-choices">
      {keys.map((key) => {
        const options = proof[key] || []
        return (
          <div key={key}>
            <b>{fieldLabel(t, values.mode, key) || (fields[key] ? t(...fields[key]) : key)}</b>
            {options.map((v, i) => {
              const content = (
                <>
                  <b>{describe(t, key, v.value)}</b>
                  <SourceLine item={v} />
                </>
              )
              return change ? (
                <button
                  type="button"
                  className="reading-pick"
                  key={i}
                  aria-pressed={values[key] === v.value}
                  onClick={() => change({ ...values, [key]: v.value })}
                >
                  {content}
                </button>
              ) : (
                <div key={i} className="reading-row">
                  {content}
                </div>
              )
            })}
            {values[key] && change && (
              <small>
                {t("采用 ", "Selected ")}
                {describe(t, key, values[key])}
              </small>
            )}
          </div>
        )
      })}
    </div>
  )
}

const support: Record<ProviderCheck["status"], [string, string]> = {
  agrees: ["本地识别一致", "Matches local reading"],
  different: ["与原文取值不同", "Different from local reading"],
  located: ["找到原文片段", "Text located"],
  uncertain: ["需要核实", "Uncertain"],
  conflict: ["原文有多种取值", "Conflicting source values"],
  unsupported: ["找不到原文依据，已排除", "No matching source, excluded"],
  detail: ["该行不能作为整票合计", "Not a verified shipment total"],
  image: ["请对照图片核实", "Compare with image"],
}
const outcome: Record<NonNullable<ProviderCheck["decision"]>, [string, string]> = {
  agrees: ["沿用本地取值", "Local value used"],
  review: ["待核对", "Needs review"],
  conflict: ["请先解决原文差异", "Resolve source conflict first"],
  ignored: ["未采用", "Not used"],
  verified: ["沿用人工复核结果", "Verified value kept"],
  accepted: ["人工采纳", "Accepted"],
  corrected: ["人工更正", "Corrected"],
  kept: ["保留原状", "Unchanged"],
}

export function ModelEvidence({
  checks,
  values,
  pick,
  selected,
  document = false,
  baseline,
}: {
  checks?: Record<string, ProviderCheck>
  values: Record<string, string>
  pick?: (key: string, value: string) => void
  selected?: Record<string, string>
  document?: boolean
  baseline?: Record<string, string>
}) {
  const { t } = useLang()
  if (!checks) return null
  const review = !!pick
  const ordered = Object.entries(checks).filter(
    ([, v]) => !review || document || v.decision === "review",
  )
  if (!ordered.length)
    return document ? <p>{t("模型未提供可用字段。", "No model suggestions.")}</p> : null
  return (
    <section className="reading-model">
      <h3>{t("对照模型建议", "Review model suggestions")}</h3>
      {review && (
        <p>
          {document
            ? t("逐项对照原件。选择后仍须保存复核结果。", "Compare each field and save your review.")
            : t(
                "逐项选择，或在表单中输入更正值。重算不会再次请求模型。",
                "Choose each value or enter your corrections. Replanning does not call the model again.",
              )}
        </p>
      )}
      {ordered
        .sort((a, b) => Number(b[1].decision === "review") - Number(a[1].decision === "review"))
        .map(([k, v]) => {
          const original = (document ? baseline?.[k] : v.original) || ""
          const decision = v.decision
          const current = values[k] || ""
          const picked = selected?.[k] === current || current !== original
          const display = (value: string) => (value ? describe(t, k, value) : t("留空", "Blank"))
          return (
            <div key={k} className={"model-check check-" + v.status}>
              <div>
                <b>{fieldLabel(t, values.mode, k) || (fields[k] ? t(...fields[k]) : k)}</b>
                <strong>{t(...support[v.status])}</strong>
              </div>
              {v.status !== "unsupported" && v.status !== "detail" && (
                <p>
                  {t("建议值 ", "Suggested ")}
                  <b>{display(v.value)}</b>
                  {original !== v.value && (
                    <>
                      {" "}
                      · {t("原值 ", "Original ")}
                      {display(original)}
                    </>
                  )}
                </p>
              )}
              {v.fragment && (
                <SourceLine
                  item={{ value: v.value, source: "model", line: v.line, fragment: v.fragment }}
                />
              )}
              {review && v.status !== "unsupported" && v.status !== "detail" && (
                <div className="actions">
                  <button
                    className="btn tiny"
                    type="button"
                    aria-pressed={picked && current === v.value}
                    onClick={() => pick(k, v.value)}
                  >
                    {t("采用建议", "Use suggestion")}
                  </button>
                  {!document && original !== v.value && (
                    <button
                      className="btn tiny"
                      type="button"
                      aria-pressed={picked && current === original}
                      onClick={() => pick(k, original)}
                    >
                      {original ? t("保留原值", "Keep original") : t("留空", "Keep blank")}
                    </button>
                  )}
                  {picked && (
                    <small>
                      {t("已选 ", "Selected ")}
                      {display(current)}
                    </small>
                  )}
                </div>
              )}
              {!review && decision && <small>{t(...outcome[decision])}</small>}
            </div>
          )
        })}
    </section>
  )
}

const gridMessages: Record<TableNote["status"], [string, string]> = {
  checked: ["明细与合计一致", "Line totals verified"],
  missing: ["没有明确的整票合计", "Shipment total not supplied"],
  layout: ["表列无法核对", "Column layout unclear"],
  check: ["明细与合计无法核对", "Totals could not be verified"],
  limit: ["超过表格核对范围", "Table exceeds review limit"],
  multiple: ["发现多组明细", "Multiple groups of lines"],
  unlabelled: ["多行数据缺少表头", "Repeated lines without headings"],
}
export function TableNotes({ rows }: { rows?: TableNote[] }) {
  const { t } = useLang()
  if (!rows?.length) return null
  return (
    <details className="reading-table" open={rows.some((v) => v.status !== "checked")}>
      <summary>
        {t("核对文本中的表格", "Review tables in the text")} · {rows.length}
      </summary>
      {rows.map((row, i) => (
        <div key={i}>
          <b>
            {sourceLabel(t, { source: row.source, value: "", edition: row.edition })} ·{" "}
            {t("第 ", "Lines ")}
            {row.first}–{row.last}
            {t(" 行", "")}
          </b>
          <p>{t(...gridMessages[row.status])}</p>
          <small>
            {row.status === "checked"
              ? row.fields.map((key) => t(...fields[key])).join(" · ")
              : t(
                  "未从这组明细填入整票数字。请核对原件，或补交带单位的装箱表。",
                  "No shipment totals taken from these lines. Check the original or request a packing sheet with units.",
                )}
          </small>
        </div>
      ))}
    </details>
  )
}
