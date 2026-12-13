// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { SourceValue } from "./types"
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
