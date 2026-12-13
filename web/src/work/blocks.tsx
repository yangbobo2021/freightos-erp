// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { AlertCircle, ArrowUpRight, Info } from "lucide-react"
import { useLang } from "../api"
import { timestamp } from "../labels"
import { StopMap } from "./stops"
import type { Cell, Data, Fact, Note, Phrase } from "./types"

export function ValueView({ cell }: { cell: Cell }) {
  const { t } = useLang()
  const attrs = cell && typeof cell === "object" && !Array.isArray(cell) ? cell : undefined
  const v = attrs ? attrs.value : cell
  const text = Array.isArray(v)
    ? t(...v)
    : v == null || v === ""
      ? "—"
      : attrs?.kind === "time"
        ? timestamp(String(v))
        : typeof v === "boolean"
          ? v
            ? t("是", "Yes")
            : t("否", "No")
          : String(v)
  const tone = attrs?.tone
  const main = attrs?.to ? (
    <Link className="link" to={attrs.to}>
      {text}
    </Link>
  ) : tone ? (
    <span className={"badge status-" + tone}>{text}</span>
  ) : (
    text
  )
  if (!attrs?.hint) return <>{main}</>
  return (
    <div className="work-tuple">
      {main}
      <small>{attrs.hint}</small>
    </div>
  )
}

export function Notes({ notes }: { notes: Note[] }) {
  const { t } = useLang()
  return notes.length ? (
    <div className="work-notes">
      {notes.map((n, i) => {
        const Icon = n.tone === "warning" ? AlertCircle : Info
        const body = (
          <>
            <Icon size={17} />
            <span>{t(...n.text)}</span>
          </>
        )
        return n.to ? (
          <Link key={i} className={"work-note " + n.tone} to={n.to}>
            {body}
            <ArrowUpRight size={16} />
          </Link>
        ) : (
          <div key={i} className={"work-note " + n.tone}>
            {body}
          </div>
        )
      })}
    </div>
  ) : null
}
export function Measures({ values }: { values: Fact[] }) {
  const { t } = useLang()
  if (!values.length) return null
  return (
    <dl className="work-stats card">
      {values.map(([name, value], i) => (
        <div key={i}>
          <dt>{t(...name)}</dt>
          <dd>
            <ValueView cell={value} />
          </dd>
        </div>
      ))}
    </dl>
  )
}
export function Grid({ columns, rows, title }: { columns: Phrase[]; rows: Cell[][]; title?: Phrase }) {
  const { t } = useLang()
  return (
    <div className="work-scroll">
      <table aria-label={title ? t(...title) : undefined}>
        <thead>
          <tr>
            {columns.map((c, i) => (
              <th key={i} scope="col">
                {t(...c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((v, k) => (
                <td key={k} data-col={columns[k] ? t(...columns[k]) : undefined}>
                  <ValueView cell={v} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Block({ section: s, embedded = false }: { section: Data; embedded?: boolean }) {
  const { t } = useLang()
  if (s.proofImage)
    return (
      <figure className="work-proof">
        <img src={s.proofImage} alt={t(...s.title)} />
        <figcaption>{t(...s.title)}</figcaption>
      </figure>
    )
  if (s.path?.length) return <StopMap title={t(...s.title)} rows={s.path} embedded={embedded} />
  if (!s.rows?.length && !s.facts?.length && !s.empty?.[0]) return null
  return (
    <section className={"work-block " + (embedded ? "embedded" : "card")}>
      {s.title[0] && (
        <h2>
          {t(...s.title)}
          {s.rows && <span>{s.rows.length}</span>}
        </h2>
      )}
      {s.facts ? (
        <dl className="work-facts">
          {s.facts.map(([key, value], i) => (
            <div key={i}>
              <dt>{t(...key)}</dt>
              <dd>
                <ValueView cell={value} />
              </dd>
            </div>
          ))}
        </dl>
      ) : s.rows?.length ? (
        <Grid columns={s.columns || []} rows={s.rows} title={s.title} />
      ) : (
        <p className="work-blank">{s.empty ? t(...s.empty) : ""}</p>
      )}
    </section>
  )
}
