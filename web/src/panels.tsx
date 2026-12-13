// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, type ReactNode } from "react"
import { Link } from "react-router-dom"
import { Check, Clipboard, Printer, PenLine, ChevronRight, AlertTriangle } from "lucide-react"
import { useApp, useLang } from "./api"
import { fields, labels, nouns, writers } from "./labels"
import { Add, Brand } from "./ui"
import { Related } from "./collection"
import type { AnyRow, Conflict, Draft, Kind, Row } from "./types"
import type { Operation } from "./editor"

export type Dispatch = (op: Operation) => void
export type PanelProps<T> = { row: T; run: Dispatch }
export function Card({
  title,
  actions,
  children,
  flush = false,
}: {
  title: ReactNode
  actions?: ReactNode
  children: ReactNode
  flush?: boolean
}) {
  return (
    <section className="card">
      <div className="card-header">
        <h2>{title}</h2>
        {actions && <div className="actions">{actions}</div>}
      </div>
      {flush ? children : <div className="card-body inner">{children}</div>}
    </section>
  )
}
export function See({
  kind,
  id,
  children,
  tab,
}: {
  kind: Kind
  id: number | null
  children?: ReactNode
  tab?: string
}) {
  const { t } = useLang()
  if (!id) return <>—</>
  return (
    <Link className="link see" to={"/" + kind + "/" + id + (tab ? "?tab=" + tab : "")}>
      {children || t("查看", "View ") + t(...nouns[kind])}
      <ChevronRight size={13} />
    </Link>
  )
}
export function EditButton({ kind, row, text }: { kind: Kind; row: AnyRow; text?: string }) {
  const { open, workspace } = useApp(),
    { t } = useLang()
  if (!writers[kind].includes(workspace.role)) return null
  return (
    <button className="btn" onClick={() => open({ kind, edit: row, stay: true })}>
      <PenLine size={15} />
      {text || t("编辑", "Edit")}
    </button>
  )
}
export function RelatedCard({
  kind,
  filters,
  initial,
  allow = true,
  title,
}: {
  kind: Kind
  filters: Draft
  initial?: Draft
  allow?: boolean
  title?: string
}) {
  const { t } = useLang(),
    { workspace, open } = useApp()
  return (
    <Card
      title={title || t(...labels[kind])}
      flush
      actions={
        allow &&
        writers[kind].includes(workspace.role) && (
          <Add onClick={() => open({ kind, initial: initial || filters, stay: true })}>
            {(kind === "documents" ? t("上传", "Upload ") : t("新增", "Add ")) + t(...nouns[kind])}
          </Add>
        )
      }
    >
      <Related kind={kind} filters={filters} />
    </Card>
  )
}
export function Copy({ value, label }: { value: string; label?: string }) {
  const { t } = useLang(),
    { notice } = useApp()
  const [ok, set] = useState(false)
  return (
    <button
      className="btn"
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(value)
          set(true)
          setTimeout(() => set(false), 2500)
        } catch {
          notice(t("请选中文本后复制。", "Select the text to copy it manually."), true)
        }
      }}
    >
      {ok ? <Check size={15} /> : <Clipboard size={15} />}
      {ok ? t("已复制", "Copied") : label || t("复制", "Copy")}
    </button>
  )
}
export function Difference({ items }: { items: Conflict[] }) {
  const { t } = useLang()
  if (!items.length) return null
  return (
    <div className="issue-table">
      <h3>
        <AlertTriangle size={16} />
        {t("复核差异", "Check discrepancies")} · {items.length}
      </h3>
      {items.map((item) => (
        <div className="issue-row" key={item.field}>
          <b>{t(...fields[item.field])}</b>
          <div>
            {item.values.map((value) => (
              <span key={value.source}>
                <small>{value.source}</small> {value.value}
              </span>
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}
export function PrintButton({ text }: { text: string }) {
  return (
    <button className="btn" onClick={() => window.print()}>
      <Printer size={15} />
      {text}
    </button>
  )
}
export function Sheet({ title, row, children }: { title: string; row: Row; children: ReactNode }) {
  const { workspace } = useApp()
  const { lang } = useLang()
  return (
    <article className="only-print sheet" lang={lang}>
      <header>
        <Brand />
        <p>{workspace.name}</p>
      </header>
      <div className="section-header">
        <h1>{title}</h1>
        <h2>{row.number}</h2>
      </div>
      {children}
      <footer>
        {workspace.name} · {row.number}
      </footer>
    </article>
  )
}
