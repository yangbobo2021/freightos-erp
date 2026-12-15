// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ScanText, ArrowUpRight } from "lucide-react"
import { useApp, useLang } from "../api"
import { Card } from "../panels"
import { DownloadButton, Flag, Spinner, useSubmit } from "../ui"
import { path, type Detail, type Section } from "./types"
import { field, issue, sourceId, atLine } from "./text"

export function jump(part: number, line: number) {
  const node = document.getElementById(sourceId(part, line))
  if (!node) return
  node.focus({ preventScroll: true })
  node.scrollIntoView({ block: "center", inline: "nearest" })
}
export function Citation({ part, line }: { part: number; line: number }) {
  const { t } = useLang()
  return (
    <button type="button" className="chg-cite" onClick={() => jump(part, line)}>
      {atLine(t, part, line)}
      <ArrowUpRight size={13} />
    </button>
  )
}
export function Warnings({ flags }: { flags: string[] }) {
  const { t } = useLang()
  if (!flags.length) return null
  return (
    <div className="chg-alerts">
      {flags.map((k) => (
        <span key={k} className={k === "quoted" ? "muted" : ""}>
          {issue(t, k)}
        </span>
      ))}
    </div>
  )
}
function Scan({ item, section }: { item: Detail; section: number }) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp()
  const save = useSubmit(async (_, key) => {
    await api(path(item.id) + "/scan", { data: { section }, key, version: item.version })
    notice(t("已在本机读取，请对照原件", "Scanned locally. Check the original."))
    refresh()
  })
  return (
    <form onSubmit={save.run}>
      <button type="submit" disabled={save.busy} className="btn tiny">
        {save.busy ? <Spinner /> : <ScanText size={15} />}
        {t("本机识别附件", "Scan locally")}
      </button>
      {save.error && <Flag danger>{save.error}</Flag>}
    </form>
  )
}

function Part({ part, index, item }: { part: Section; index: number; item: Detail }) {
  const { t } = useLang()
  const name =
    part.kind === "subject"
      ? t("邮件主题", "Subject")
      : part.kind === "body"
        ? t("通知正文", "Message")
        : part.name
  const lines = part.text.split(/\r\n|[\n\v\f\r\x1c-\x1e\x85\u2028\u2029]/)
  // Render only cited lines individually. A long letter remains searchable
  // without mounting a separate control for every row of an attached sheet.
  const seen = new Set<number>()
  const register = (f: { section: number; line: number }) => {
    if (f.section === index) seen.add(f.line)
  }
  const { facts } = item
  ;[...facts.refs, ...facts.fields, ...facts.alerts].forEach(register)
  item.vessel?.rows.forEach(register)
  item.pod?.rows.forEach((r) => {
    register(r)
    for (const loc of Object.values(r.marks)) register(loc)
    if (!r.table && r.lines.length <= 80)
      r.lines.forEach((l) => register({ section: r.section, line: l.line }))
  })
  item.pod?.posted.forEach((p) => Object.values(p.decision.marks).forEach(register))
  item.calls.forEach((event) => register(event.plan.line))
  item.actions.forEach((action) =>
    action.proposal.decisions.forEach((d) => {
      if (d.source) register(d.source)
    }),
  )
  const points = [...seen].sort((a, b) => a - b)
  let previous = 0
  return (
    <section className="chg-part">
      <h3>
        <span>{index + 1}</span>
        {name}
      </h3>
      {part.kind === "unread" ? (
        <>
          <p>{t("未提取到文本，请核对原件。", "No text extracted. Check the original.")}</p>
          {item.can_scan && <Scan item={item} section={index} />}
        </>
      ) : (
        <>
          {part.engine && (
            <p>
              {t("已识别", "Scanned")} {part.scanned} / {part.pages} {t("页", "pages")} · {part.engine}
              {!!part.blank?.length &&
                " · " + t("未读出文字的页 ", "No text on pages ") + part.blank.join(", ")}
              {!!part.uncertain?.length &&
                " · " +
                  t("需核对的行 ", "Check lines ") +
                  part.uncertain.slice(0, 16).join(", ") +
                  (part.uncertain.length > 16 ? "…" : "")}
            </p>
          )}
          {part.truncated && <p className="chg-risk">{issue(t, "truncated")}</p>}
          <div className="chg-letter" dir="auto">
            {points.map((n) => {
              const before = lines.slice(previous, n - 1)
              previous = n
              const pos = part.positions?.[n - 1]
              return (
                <div key={n}>
                  {before.length > 0 && <div>{before.join("\n")}</div>}
                  <div
                    className={"chg-line" + (part.uncertain?.includes(n) ? " check-again" : "")}
                    id={sourceId(index, n)}
                    tabIndex={-1}
                  >
                    <small>
                      {pos ? t("页 ", "Page ") + pos.page + " · " : ""}
                      {t("行 ", "Line ")}
                      {n}
                    </small>
                    {lines[n - 1]}
                  </div>
                </div>
              )
            })}
            {lines.slice(previous).join("\n")}
          </div>
        </>
      )}
    </section>
  )
}
export default function Source({ item }: { item: Detail }) {
  const { t } = useLang()
  return (
    <aside className="chg-source">
      <Card
        title={t("来件原文", "Source")}
        actions={
          <DownloadButton
            path={path(item.id) + "/original"}
            name={item.filename}
            label={t("下载原件", "Download original")}
          />
        }
        flush
      >
        <div className="chg-paper">
          <div className="chg-file">
            <b dir="auto">{item.subject}</b>
            <small>
              {item.sender && item.sender + " · "}
              {item.filename}
            </small>
            <details>
              <summary>{t("原件校验值", "Original checksum")}</summary>
              <code>SHA-256 · {item.checksum}</code>
            </details>
          </div>
          {item.sections.map((part, i) => (
            <Part key={i} part={part} index={i} item={item} />
          ))}
        </div>
      </Card>
    </aside>
  )
}
export function Evidence({ item }: { item: Detail }) {
  const { t } = useLang()
  return (
    <>
      {!!item.facts.refs.length && (
        <div className="chg-refs">
          {item.facts.refs.map((r, i) => (
            <button
              type="button"
              key={i}
              onClick={() => jump(r.section, r.line)}
              title={atLine(t, r.section, r.line)}
            >
              <small>
                {r.replacement ? t("新", "New ") : ""}
                {field(t, r.key)}
              </small>
              <b>{r.value}</b>
              <ArrowUpRight size={13} />
            </button>
          ))}
        </div>
      )}
      <Warnings flags={item.facts.warnings} />
      {!!item.facts.alerts.length && (
        <div className="chg-alerts">
          {item.facts.alerts.map((a, i) => (
            <div key={i}>
              {a.quote}
              <Citation part={a.section} line={a.line} />
            </div>
          ))}
        </div>
      )}
    </>
  )
}
