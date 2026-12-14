// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ChevronLeft, ChevronRight, FileText, Printer } from "lucide-react"
import { PaperLocale, usePaperLanguage } from "../paper-language"
import { Code } from "../barcode"
import { useApp, useLang } from "../api"
import { Block } from "./blocks"
import type { Copy, Marks } from "./types"

function Labels({ marks: m, from, to }: { marks: Marks; from: number; to: number }) {
  const { t } = useLang()
  return (
    <div className="work-labels">
      {Array.from({ length: Math.max(0, Math.min(m.pieces, to, from + 199) - from + 1) }, (_, i) => (
        <section key={i}>
          <header>
            <b>{m.master}</b>
            <strong>
              {i + from} / {m.pieces}
            </strong>
          </header>
          <div className="mark-lane">
            {m.from} → <b>{m.to}</b>
          </div>
          {m.house && <b>HAWB · {m.house}</b>}
          <small>{t("内部件号", "Internal package ID")}</small>
          <Code value={m.ref + "-" + String(i + from).padStart(5, "0")} />
        </section>
      ))}
    </div>
  )
}

export function PrintCopies({ docs }: { docs: Copy[] }) {
  const { workspace } = useApp()
  const { t } = useLang()
  const [selected, pick] = useState(0)
  const [from, setFrom] = useState(1)
  const [to, setTo] = useState(1)
  const doc = docs[selected] || docs[0]
  const marks = doc.marks
  const paper = usePaperLanguage(docs[0].code)
  function batch(start: number, end: number) {
    setFrom(Math.max(1, start))
    setTo(Math.min(marks?.pieces || 1, end))
  }
  const invalid =
    !!marks &&
    (!Number.isInteger(from) ||
      !Number.isInteger(to) ||
      from < 1 ||
      to < from ||
      to > marks.pieces ||
      to - from > 199)
  return (
    <>
      <header className="work-print-controls card noprint">
        <FileText size={17} />
        <select
          aria-label={t("选择单据", "Document")}
          value={selected}
          onChange={(e) => {
            const i = Number(e.target.value)
            pick(i)
            setFrom(1)
            setTo(Math.min(200, docs[i].marks?.pieces || 1))
          }}
        >
          {docs.map((d, i) => (
            <option key={i} value={i}>
              {t(...d.title)} · {d.code}
            </option>
          ))}
        </select>
        {paper.selector}
        {marks && (
          <>
            <label>
              {t("从", "From")}
              <input
                type="number"
                name="from"
                min="1"
                value={from || ""}
                onChange={(e) => setFrom(Number(e.target.value))}
              />
            </label>
            <label>
              {t("至", "To")}
              <input
                type="number"
                name="to"
                value={to || ""}
                min="1"
                max={marks.pieces}
                onChange={(e) => setTo(Number(e.target.value))}
              />
            </label>
            <small>/ {marks.pieces}</small>
            {marks.pieces > 200 && (
              <div className="label-batches">
                <button
                  className="icon"
                  disabled={invalid || from === 1}
                  aria-label={t("上一批标签", "Previous labels")}
                  onClick={() => batch(from - 200, from - 1)}
                >
                  <ChevronLeft size={16} />
                </button>
                <span aria-live="polite">
                  {invalid
                    ? t("每批最多 200 件", "Up to 200 pieces")
                    : t(`本批 ${to - from + 1} 件`, `${to - from + 1} in batch`)}
                </span>
                <button
                  className="icon"
                  disabled={invalid || to === marks.pieces}
                  aria-label={t("下一批标签", "Next labels")}
                  onClick={() => batch(to + 1, to + 200)}
                >
                  <ChevronRight size={16} />
                </button>
                {invalid && (
                  <button className="link" onClick={() => batch(1, 200)}>
                    {t("重置范围", "Reset range")}
                  </button>
                )}
              </div>
            )}
          </>
        )}
        <button className="btn primary" disabled={invalid} onClick={() => window.print()}>
          <Printer size={15} />
          {t("打印", "Print")}
        </button>
      </header>
      <PaperLocale language={paper.language}>
        {invalid ? (
          <p className="negative">
            {t(
              "核对起止件号，每批最多打印 200 件。",
              "Check the range. Print up to 200 pieces per batch.",
            )}
          </p>
        ) : marks ? (
          <Labels marks={marks} from={from} to={to} />
        ) : (
          <div className="work-print card" lang={paper.language}>
            <header>
              <div>
                <b>{workspace.name}</b>
                <h2>{paper.text(...doc.title)}</h2>
              </div>
              <strong>{doc.code}</strong>
            </header>
            {doc.barcode && <Code value={doc.barcode} />}
            {doc.sections.map((s, i) => (
              <Block key={i} section={s} embedded />
            ))}
            <footer>{paper.text(...doc.footer)}</footer>
          </div>
        )}
      </PaperLocale>
    </>
  )
}
