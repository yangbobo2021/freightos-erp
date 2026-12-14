// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLayoutEffect, useRef, useState, type ReactNode, type FormEvent } from "react"
import { describe, fieldLabel } from "./movement"
import { createPortal } from "react-dom"
import { Link } from "react-router-dom"
import {
  AlertCircle,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  FileSearch,
  LoaderCircle,
  X,
  Check,
  ArrowLeft,
  Download,
  Plus,
} from "lucide-react"
import { useApp, useLang, saveBlob, type Slot } from "./api"
import { port, states, stages, fields } from "./labels"

export function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark">
        <i />
        <i />
        <i />
      </span>
      Portfold
    </div>
  )
}
export function Spinner() {
  return <LoaderCircle size={19} className="spin" aria-label="Loading" />
}
export function Load({ error, retry }: { error?: string; retry?: () => void }) {
  const { t } = useLang()
  return (
    <div className="status-box" role="status">
      {error ? (
        <>
          <AlertCircle size={22} />
          {error}
          {retry && (
            <button className="btn" onClick={retry}>
              {t("重试", "Retry")}
            </button>
          )}
        </>
      ) : (
        <Spinner />
      )}
    </div>
  )
}
export function Empty({ children, action }: { children?: Slot; action?: Slot }) {
  const { t } = useLang()
  return (
    <div className="status-box empty">
      <FileSearch strokeWidth={1.4} size={30} />
      {children || t("暂无记录", "No records yet")}
      {action}
    </div>
  )
}
export function Heading({
  title,
  subtitle,
  actions,
  back,
}: {
  title: Slot
  subtitle?: Slot
  actions?: Slot
  back?: string
}) {
  const { t } = useLang()
  return (
    <div className="heading">
      <div>
        {back && (
          <Link className="back" to={back}>
            <ArrowLeft size={14} />
            {t("返回列表", "Back to list")}
          </Link>
        )}
        <h1>{title}</h1>
        {subtitle && <div className="subtitle">{subtitle}</div>}
      </div>
      <div className="actions">{actions}</div>
    </div>
  )
}
export function Add({ onClick, children }: { onClick: () => void; children: Slot }) {
  return (
    <button className="btn primary" onClick={onClick}>
      <Plus size={17} />
      {children}
    </button>
  )
}
export function Status({
  value,
  stage = false,
  text,
}: {
  value: string
  stage?: boolean
  text?: string
}) {
  const { t } = useLang()
  const label = (stage ? stages : states)[value]
  return (
    <span className={"badge status-" + (stage && value === "draft" ? "planned" : value)}>
      {text || (label ? t(...label) : value)}
    </span>
  )
}
export function Lane({ from, to, codes = false }: { from: string; to: string; codes?: boolean }) {
  const { ports } = useApp(),
    { lang } = useLang()
  return (
    <span className="lane" title={from + " → " + to}>
      {codes ? from : port(ports, lang, from)}
      <ArrowRight size={14} />
      {codes ? to : port(ports, lang, to)}
    </span>
  )
}
export function Flag({ children, danger = false }: { children: Slot; danger?: boolean }) {
  return (
    <div className={"info " + (danger ? "danger" : "")} role={danger ? "alert" : "note"}>
      <AlertCircle size={17} />
      <div>{children}</div>
    </div>
  )
}
export function Modal({
  title,
  close,
  children,
  size = "",
  locked = false,
}: {
  title: Slot
  close: () => void
  children: ReactNode
  size?: string
  locked?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const { t } = useLang()
  useLayoutEffect(() => {
    const node = ref.current!
    node.showModal()
    return () => node.close()
  }, [])
  return createPortal(
    <dialog
      ref={ref}
      className={"modal " + size}
      aria-label={typeof title === "string" ? title : undefined}
      onCancel={(e) => {
        e.preventDefault()
        if (!locked) close()
      }}
    >
      <header>
        <h2>{title}</h2>
        <button
          type="button"
          className="icon"
          aria-label={t("关闭", "Close")}
          onClick={close}
          disabled={locked}
        >
          <X />
        </button>
      </header>
      {children}
    </dialog>,
    document.body,
  )
}
export function Pager({
  page,
  total,
  onPage,
  limit = 30,
}: {
  page: number
  total: number
  onPage: (page: number) => void
  limit?: number
}) {
  const { t } = useLang()
  const last = Math.max(1, Math.ceil(total / limit))
  return (
    <footer className="pager">
      <span>{t("共 " + total + " 条记录", total + " records")}</span>
      <div className="actions">
        <button
          type="button"
          className="icon"
          aria-label={t("上一页", "Previous page")}
          onClick={() => onPage(page - 1)}
          disabled={page === 1}
        >
          <ChevronLeft />
        </button>
        {page} / {last}
        <button
          type="button"
          className="icon"
          aria-label={t("下一页", "Next page")}
          onClick={() => onPage(page + 1)}
          disabled={page >= last}
        >
          <ChevronRight />
        </button>
      </div>
    </footer>
  )
}
export function DetailList({ items }: { items: [Slot, Slot][] }) {
  return (
    <dl className="details">
      {items.map(([name, value], i) => (
        <div key={i}>
          <dt>{name}</dt>
          <dd>{value !== null && value !== undefined && value !== "" ? value : "—"}</dd>
        </div>
      ))}
    </dl>
  )
}
export function ObjectDetails({ data, keys }: { data: object; keys: string[] }) {
  const { t } = useLang()
  return (
    <DetailList
      items={keys.map((key) => {
        const mode = String((data as { mode?: string }).mode || "")
        const val = (data as Record<string, Slot>)[key]
        return [
          (mode ? fieldLabel(t, mode, key) : undefined) || (fields[key] ? t(...fields[key]) : key),
          typeof val === "string" ? describe(t, key, val) : val,
        ]
      })}
    />
  )
}
export function DownloadButton({ path, name, label }: { path: string; name: string; label?: string }) {
  const { api, notice } = useApp(),
    { t } = useLang()
  const [loading, setLoading] = useState(false)
  return (
    <button
      type="button"
      className="btn"
      disabled={loading}
      onClick={async () => {
        setLoading(true)
        try {
          saveBlob(await api<Blob>(path, { download: true }), name)
        } catch (e) {
          notice((e as Error).message, true)
        } finally {
          setLoading(false)
        }
      }}
    >
      {loading ? <Spinner /> : <Download size={16} />}
      {label ?? t("下载原件", "Download")}
    </button>
  )
}
export function FormFooter({
  busy,
  waiting,
  close,
  submit,
  error,
  danger,
}: {
  busy: boolean
  close: () => void
  submit?: Slot
  error?: string
  danger?: boolean
  waiting?: string
}) {
  const { t } = useLang()
  return (
    <footer className="form-footer">
      {error && <Flag danger>{error}</Flag>}
      <div className="actions">
        <button disabled={busy} type="button" className="btn" onClick={close}>
          {t("取消", "Cancel")}
        </button>
        <button
          type="submit"
          disabled={busy || !!waiting}
          className={"btn " + (danger ? "destructive" : "primary")}
        >
          {busy || waiting ? (
            <LoaderCircle size={17} className="spin" aria-hidden />
          ) : (
            <Check size={17} />
          )}
          {waiting || submit || t("保存", "Save")}
        </button>
      </div>
    </footer>
  )
}
export function useSubmit(submit: (form: FormData, key: string) => Promise<void>) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const lock = useRef(false)
  const id = useRef(crypto.randomUUID())
  async function run(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (lock.current) return
    lock.current = true
    setBusy(true)
    setError("")
    try {
      await submit(new FormData(e.currentTarget), id.current)
      id.current = crypto.randomUUID()
    } catch (e) {
      setError((e as Error).message)
      if (e instanceof Error && e.name !== "TypeError") id.current = crypto.randomUUID()
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  return { busy, error, run }
}
