// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useRef, useEffect, useState } from "react"
import { FileText, Printer } from "lucide-react"
import JsBarcode from "jsbarcode"
import { useApp, useLang } from "../api"
import { Block } from "./blocks"
import type { Copy, Marks } from "./types"

function Code({ value }: { value: string }) {
  const svg = useRef<SVGSVGElement>(null)
  useEffect(() => {
    if (svg.current)
      JsBarcode(svg.current, value, {
        format: "CODE128",
        height: 46,
        width: 2,
        margin: 8,
        fontSize: 15,
        font: "monospace",
      })
  }, [value])
  return <svg ref={svg} aria-label={value} role="img" />
}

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
          </>
        )}
        <button className="btn primary" disabled={invalid} onClick={() => window.print()}>
          <Printer size={15} />
          {t("打印", "Print")}
        </button>
      </header>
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
        <div className="work-print card">
          <header>
            <div>
              <b>{workspace.name}</b>
              <h2>{t(...doc.title)}</h2>
            </div>
            <strong>{doc.code}</strong>
          </header>
          {doc.barcode && <Code value={doc.barcode} />}
          {doc.sections.map((s, i) => (
            <Block key={i} section={s} embedded />
          ))}
          <footer>{t(...doc.footer)}</footer>
        </div>
      )}
    </>
  )
}
