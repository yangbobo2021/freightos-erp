// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { useLang } from "../api"
import { fields, timestamp, type T } from "../labels"
import { fieldLabel } from "../movement"
import type { Recall, HistoryScope } from "../types"
import "./recall.css"

export function label(t: T, key: string, mode = "") {
  return fieldLabel(t, mode, key) || (fields[key] ? t(...fields[key]) : key)
}

export function Coverage({ scope }: { scope: HistoryScope }) {
  const { t } = useLang()
  const { sampled, similar, comparable, conflicts, insufficient, copied, disabled } = scope
  const names = (keys: string[]) => keys.map((k) => label(t, k)).join(" · ")
  const counts = (group: Record<string, number>) =>
    Object.entries(group)
      .map(([k, n]) => label(t, k) + " × " + n)
      .join(" · ")
  return (
    <details className="recall-scope">
      <summary>
        {t(
          "已查 " + sampled + " 份历史委托，" + comparable + " 份相似且条件相符",
          "History checked · " + comparable + " comparable out of " + sampled,
        )}
      </summary>
      <div>
        <p>
          {t(
            "同一客户与发件人，近 " +
              scope.days +
              " 天。按复核时间检查最近 " +
              scope.limit +
              " 份，" +
              similar +
              " 份文本相似。",
            "Same sender and customer within " +
              scope.days +
              " days. Up to " +
              scope.limit +
              " recent reviews. Text matches · " +
              similar +
              ".",
          )}
        </p>
        {scope.limited && (
          <p>{t("已到检索上限，未使用更早记录。", "Older records fall outside the search limit.")}</p>
        )}
        {scope.ambiguous && (
          <p>
            {t(
              "业务条件有多种取值，请先核对本次来件。",
              "Resolve conflicting routing or cargo details in this enquiry first.",
            )}
          </p>
        )}
        {conflicts.length > 0 && (
          <p>
            <b>{t("取值不一", "Conflicting values")}</b> · {names(conflicts)}
          </p>
        )}
        {insufficient.length > 0 && (
          <p>
            <b>{t("独立依据不足两份", "Fewer than two independent sources")}</b> · {names(insufficient)}
          </p>
        )}
        {Object.keys(copied).length > 0 && (
          <p>
            <b>{t("排除沿用值", "Inherited values excluded")}</b> · {counts(copied)}
          </p>
        )}
        {Object.keys(disabled).length > 0 && (
          <p>
            <b>{t("已暂停引用", "Excluded by reviewer")}</b> · {counts(disabled)}
          </p>
        )}
        <p>
          {t(
            "同一字段须有两份以上独立记录且取值一致。每项列出最相关的五份，百分比仅表示文本相似度。",
            "Each suggestion requires at least two independent, consistent values. Percentages on the top five examples measure text similarity only.",
          )}
        </p>
      </div>
    </details>
  )
}

export function Evidence({ row }: { row: Recall["suggestions"][string] }) {
  const { t } = useLang()
  return (
    <div className="recall-evidence">
      <small>
        {t(
          (row.support ?? row.examples.length) + " 份一致",
          "Agreeing sources · " + (row.support ?? row.examples.length),
        )}
      </small>
      {row.examples.map((x) => (
        <Link
          className="link"
          to={"/inbox/" + x.id}
          key={x.id}
          target="_blank"
          rel="noopener noreferrer"
          title={
            t("文本相似度 ", "Text similarity ") +
            x.similarity +
            "%" +
            (x.reviewed_at ? " · " + timestamp(x.reviewed_at) : "")
          }
        >
          {x.number} v{x.version} · {x.similarity}% ↗
        </Link>
      ))}
    </div>
  )
}
