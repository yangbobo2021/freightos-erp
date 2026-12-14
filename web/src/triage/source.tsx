// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLayoutEffect, useRef, useState } from "react"
import { ArrowDownRight, FileText, ChevronLeft, ChevronRight } from "lucide-react"
import { useLang } from "../api"
import { evidence, sectionName, type Reading, type Option, type Citation } from "./data"

const batch = 100

export default function Source({
  plan,
  choice,
  part,
}: {
  plan: Reading
  choice?: Option
  part: string
}) {
  const { t } = useLang(),
    sections = plan.sections,
    labels = evidence(t)
  const marks =
    choice?.marks ??
    Array.from(
      new Map(
        plan.choices
          .flatMap((v) => v.marks.filter((item) => v.explicit || item.kind === "qualifier"))
          .map((m) => [m.kind, m]),
      ).values(),
    )
  const initial = marks[0]
  const chosen = part !== "" ? sections.findIndex((s) => s.part === Number(part)) : -1
  const first =
    chosen >= 0
      ? chosen
      : (initial?.section ??
        Math.max(
          0,
          sections.findIndex((s) => s.text),
        ))
  const initialLine = marks.find((v) => v.section === first)?.line ?? 1
  const [position, go] = useState({ index: first, line: initialLine })
  const box = useRef<HTMLDivElement>(null)
  const { index, line } = position,
    active = sections[index]
  const all = active.text.split(/\r\n|[\n\r\v\f\u001c-\u001e\u0085\u2028\u2029]/)
  const start = Math.floor((line - 1) / batch) * batch
  const jump = (m: Citation) => {
    go({ index: m.section, line: m.line })
    box.current?.focus({ preventScroll: true })
    box.current?.scrollIntoView({ block: "nearest" })
  }
  useLayoutEffect(() => {
    const node = box.current
    const selected = node?.querySelector<HTMLElement>("[aria-current=location]")
    if (node) node.scrollTop = selected ? Math.max(0, selected.offsetTop - node.clientHeight / 3) : 0
  }, [position])
  return (
    <div className="in-reader">
      <div className="in-reader-top">
        <div className="in-original">
          <FileText size={17} />
          <strong>{plan.filename || t("粘贴原文", "Pasted message")}</strong>
        </div>
        <select
          aria-label={t("查看原文位置", "Source section")}
          value={index}
          onChange={(e) => go({ index: Number(e.target.value), line: 1 })}
        >
          {sections.map((s, i) => (
            <option key={i} value={i}>
              {sectionName(t, s)}
            </option>
          ))}
        </select>
      </div>
      <div
        tabIndex={0}
        ref={box}
        role="region"
        className="in-content"
        aria-label={t("原文内容", "Source text")}
      >
        {active.text ? (
          all.slice(start, start + batch).map((s, n) => {
            const num = start + n + 1
            const hit = marks.some((m) => m.section === index && m.line === num)
            return (
              <div
                key={num}
                className={hit ? "hit" : undefined}
                aria-current={num === line ? "location" : undefined}
              >
                <span aria-hidden="true">{num}</span>
                <div>{s || " "}</div>
              </div>
            )
          })
        ) : (
          <p>{t("未读到文字，请核对原始文件。", "No text found. Refer to the original file.")}</p>
        )}
      </div>
      {all.length > batch && (
        <div className="in-pager">
          <button
            type="button"
            className="btn"
            disabled={!start}
            onClick={() => go({ index, line: start - batch + 1 })}
          >
            <ChevronLeft size={15} />
            {t("上一页", "Previous")}
          </button>
          <span>
            {start + 1}–{Math.min(start + batch, all.length)} / {all.length}
          </span>
          <button
            type="button"
            className="btn"
            disabled={start + batch >= all.length}
            onClick={() => go({ index, line: start + batch + 1 })}
          >
            {t("下一页", "Next")}
            <ChevronRight size={15} />
          </button>
        </div>
      )}
      <div className="in-evidence">
        <h3>{t("判断依据", "Evidence")}</h3>
        {marks.length ? (
          <div className="in-marks">
            {marks.map((m) => (
              <button key={m.kind} type="button" title={m.quote} onClick={() => jump(m)}>
                <strong>
                  <ArrowDownRight size={14} />
                  {labels[m.kind]}
                </strong>
                <span>
                  {sectionName(t, sections[m.section])} · {t("第 ", "L")}
                  {m.line}
                  {t(" 行", "")}
                </span>
                <span className="in-quote">{m.quote}</span>
              </button>
            ))}
          </div>
        ) : (
          <small>
            {t(
              "没有直接依据，请核对原件再决定。",
              "No direct evidence. Check the original before proceeding.",
            )}
          </small>
        )}
      </div>
      <details className="in-checksum">
        <summary>
          {t("原件校验", "File verification")} · {plan.size.toLocaleString()} B
        </summary>
        <small>SHA-256 · {plan.checksum}</small>
        {active.checksum && active.checksum !== plan.checksum && (
          <small>
            {t("附件", "Attachment")} · {active.checksum}
          </small>
        )}
        <small>
          {t("本地识别版本", "Local reader")} · {plan.version}
        </small>
      </details>
    </div>
  )
}
