// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useRef, useEffect, useId } from "react"
import { CalendarClock, ChevronDown, Plus, Trash2, X } from "lucide-react"
import { useLang, useQuery, useDebounced } from "../api"
import { AirportField } from "../editor"
import { ScanInput } from "./scan"
import { PhotoInput, SignatureInput } from "./proof"
import { Spinner } from "../ui"
import type { Field, Values, Value } from "./types"

type Selection = { id: number; text: string }

export function defaults(fields: Field[], init: Values = {}) {
  const data: Values = {}
  for (const f of fields) {
    const value = init[f.name] ?? f.default
    if (f.kind === "lines") {
      const lines = Array.isArray(value) ? value : []
      data[f.name] = (lines.length ? lines : Array.from({ length: Number(f.min) || 0 }, () => ({}))).map(
        (r) => defaults(f.fields!, r),
      )
    } else {
      data[f.name] = value ?? (f.kind === "bool" ? false : "")
    }
  }
  return data
}

function Reference({
  url,
  id,
  choose,
  name,
  title,
  required,
}: {
  url: string
  id: number
  choose: (n: number | null) => void
  name: string
  title: string
  required: boolean
}) {
  const { t } = useLang()
  const [query, type] = useState("")
  const [open, show] = useState(false)
  const [selected, set] = useState<Selection>()
  const [cursor, aim] = useState(0)
  const root = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const list = useId()
  const term = useDebounced(query, 160)
  const items = useQuery<Selection[]>(open ? url + "?q=" + encodeURIComponent(term) : null)
  const initial = useQuery<Selection[]>(id && id !== selected?.id ? url + "?id=" + id : null)
  const value = id ? (id === selected?.id ? selected : initial.data?.[0]) : undefined
  useEffect(() => {
    aim(0)
  }, [term])
  useEffect(() => {
    if (!open) return
    function close(e: MouseEvent) {
      if (!root.current?.contains(e.target as Node)) show(false)
    }
    document.addEventListener("mousedown", close)
    return () => document.removeEventListener("mousedown", close)
  }, [open])
  const pick = (v: Selection) => {
    set(v)
    type("")
    choose(v.id)
    input.current?.focus()
    show(false)
  }
  const message = initial.error || items.error
  return (
    <div className="work-ref" ref={root}>
      <div className="work-refbox">
        <input
          name={name}
          ref={input}
          role="combobox"
          aria-label={title}
          autoComplete="off"
          aria-expanded={open}
          aria-controls={list}
          aria-autocomplete="list"
          aria-activedescendant={open && items.data?.[cursor] ? list + "-" + cursor : undefined}
          onFocus={() => {
            if (!id) show(true)
          }}
          onClick={() => show(true)}
          required={required && !id}
          placeholder={
            initial.loading ? t("加载中", "Loading") : t("输入编号或名称查找", "Type a name or number")
          }
          value={open ? query : value?.text || ""}
          onChange={(e) => {
            type(e.target.value)
            if (id) choose(null)
            show(true)
          }}
          onKeyDown={(e) => {
            if (e.key === "Tab") {
              show(false)
              return
            }
            if (e.key === "Escape" && open) {
              e.preventDefault()
              e.stopPropagation()
              show(false)
              return
            }
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault()
              show(true)
              const next = Math.max(
                0,
                Math.min((items.data?.length || 1) - 1, cursor + (e.key === "ArrowUp" ? -1 : 1)),
              )
              aim(next)
              document.getElementById(list + "-" + next)?.scrollIntoView({ block: "nearest" })
            }
            if (e.key === "Enter" && open) {
              e.preventDefault()
              if (items.data?.[cursor] && term === query) pick(items.data[cursor])
            }
          }}
        />
        <button
          type="button"
          className="icon"
          aria-label={id ? t("清除", "Clear") : t("展开", "Open")}
          onClick={() => {
            if (id) {
              choose(null)
              set(undefined)
              type("")
            }
            input.current?.focus()
            show(true)
          }}
        >
          {id ? <X size={15} /> : <ChevronDown size={15} />}
        </button>
      </div>
      {message && <small className="negative">{message}</small>}
      {open && (
        <div className="work-options" id={list} role="listbox" aria-label={title}>
          {items.loading ? (
            <Spinner />
          ) : items.data?.length ? (
            items.data.map((row, i) => (
              <button
                type="button"
                key={row.id}
                id={list + "-" + i}
                role="option"
                tabIndex={-1}
                aria-selected={cursor === i}
                onClick={() => pick(row)}
              >
                {row.text}
              </button>
            ))
          ) : (
            <p className="hint">{t("暂无符合条件的记录", "No matches")}</p>
          )}
        </div>
      )}
    </div>
  )
}

function zone(offset: number) {
  const pad = (n: number) => String(n).padStart(2, "0")
  return (
    (offset < 0 ? "-" : "+") + pad(Math.floor(Math.abs(offset) / 60)) + ":" + pad(Math.abs(offset) % 60)
  )
}
const zones = Array.from({ length: 105 }, (_, i) => zone(i * 15 - 720))
function TimeInput({
  value,
  name,
  title,
  required,
  update,
}: {
  value: string
  name: string
  title: string
  required: boolean
  update: (v: string) => void
}) {
  const { t } = useLang()
  const [tz, set] = useState(() =>
    value.endsWith("Z")
      ? "+00:00"
      : value.match(/[+-]\d\d:\d\d$/)?.[0] || zone(-new Date().getTimezoneOffset()),
  )
  const digits = value.replace(/(Z|[+-]\d\d:\d\d)$/, "")
  return (
    <div className="work-time">
      <CalendarClock size={14} />
      <input
        aria-label={title}
        name={name}
        type="datetime-local"
        min="1900-01-01T00:00"
        max="9998-12-31T23:59"
        step="any"
        required={required}
        value={digits}
        onChange={(e) => update(e.target.value ? e.target.value + tz : "")}
      />
      <select
        value={tz}
        aria-label={title + t(" · 时区", " · UTC offset")}
        onChange={(e) => {
          set(e.target.value)
          if (digits) update(digits + e.target.value)
        }}
      >
        {zones.map((z) => (
          <option value={z} key={z}>
            UTC{z}
          </option>
        ))}
      </select>
    </div>
  )
}
type InputProps = { f: Field; current: Value; path: string; name: string; update: (v: Value) => void }
function TextFileInput({ f, current, name, update }: InputProps) {
  const xml = f.kind === "xml"
  const edi = f.kind === "edi"
  const sheet = f.kind === "sheet"
  const format = edi ? "EDI" : xml ? "XML" : "CSV"
  const { t } = useLang()
  const [failure, fail] = useState("")
  const [loading, busy] = useState(false)
  const token = useRef(0)
  const value = String(current ?? "")
  const binary = sheet && value.startsWith("xlsx:")
  async function read(file?: File) {
    const epoch = ++token.current
    update("")
    fail("")
    busy(!!file)
    if (!file) return
    try {
      if (file.size > (f.maxLength || 0)) {
        fail(t("文件过大，请缩小批次。", "File too large. Split into smaller batches."))
        return
      }
      const contents = new Uint8Array(await file.arrayBuffer())
      if (sheet && file.name.toLowerCase().endsWith(".xlsx")) {
        let chars = ""
        for (let n = 0; n < contents.length; n += 16384)
          chars += String.fromCharCode(...contents.subarray(n, n + 16384))
        const encoded = "xlsx:" + btoa(chars)
        if (token.current !== epoch) return
        if (encoded.length > (f.maxLength || 0)) {
          fail(t("工作簿过大，请缩小批次。", "Workbook too large. Split into smaller batches."))
          return
        }
        update(encoded)
        return
      }
      const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(contents)
      if (token.current === epoch) update(text)
    } catch {
      if (token.current === epoch)
        fail(t("请使用 UTF-8 " + format + "。", "Please supply UTF-8 " + format + "."))
    } finally {
      if (token.current === epoch) busy(false)
    }
  }
  return (
    <div className="stack">
      {f.template?.length ? (
        <div>
          <a
            className="link"
            download={"portfold-" + f.name + ".csv"}
            href={
              "data:text/csv;charset=utf-8," +
              encodeURIComponent(
                "\ufeff" +
                  f.template.map((v) => '"' + t(...v).replaceAll('"', '""') + '"').join(",") +
                  "\r\n",
              )
            }
          >
            {t("下载空白清单模板", "Download blank template")} · CSV
          </a>
        </div>
      ) : null}
      <input
        type="file"
        aria-label={t(...f.label)}
        accept={
          edi
            ? ".edi,.txt,.x12,text/plain,application/edi-x12"
            : xml
              ? ".xml,application/xml,text/xml"
              : sheet
                ? ".csv,text/csv,.xlsx"
                : ".csv,text/csv"
        }
        name={name}
        onChange={(e) => void read(e.target.files?.[0])}
      />
      {loading ? (
        <Spinner />
      ) : failure ? (
        <small role="alert">{failure}</small>
      ) : value ? (
        <small>
          {t("已读取", "Loaded")} ·{" "}
          {binary
            ? "XLSX · " +
              (
                Math.floor(((value.length - 5) * 3) / 4) -
                (value.endsWith("==") ? 2 : value.endsWith("=") ? 1 : 0)
              ).toLocaleString()
            : new TextEncoder().encode(value).length.toLocaleString()}{" "}
          B
        </small>
      ) : null}
      {!binary && (
        <textarea
          name={name + "-text"}
          aria-label={t("粘贴 " + format, "Paste " + format)}
          required={f.required}
          value={value}
          readOnly={loading}
          rows={xml || edi ? 12 : 3}
          spellCheck={false}
          maxLength={f.maxLength}
          placeholder={t(
            "选择文件，或在此粘贴完整 " + format + "。",
            "Choose a file or paste " + format + " here.",
          )}
          onChange={(e) => {
            fail("")
            const pasted = e.target.value
            if (sheet && pasted.startsWith("xlsx:")) {
              fail(t("请通过文件选择器读取工作簿。", "Use the file picker for workbooks."))
              return
            }
            update(pasted)
          }}
        />
      )}
    </div>
  )
}

function Input({ f, current, path, name, update }: InputProps) {
  const { t } = useLang()
  const scalar = String(current ?? "")
  const title = t(...f.label)
  const common = { name, required: f.required, "aria-label": title, value: scalar }
  if (f.kind === "signature")
    return <SignatureInput title={title} name={name} value={scalar} set={update} />
  if (f.kind === "photo") return <PhotoInput title={title} name={name} value={scalar} set={update} />
  if (f.scanner)
    return (
      <ScanInput
        name={name}
        title={title}
        value={scalar}
        required={f.required}
        limit={f.maxLength}
        update={(v) => update(f.kind === "code" ? v.toUpperCase() : v)}
      />
    )
  if (f.kind === "ref")
    return (
      <Reference
        url={path}
        id={Number(current)}
        choose={update}
        name={name}
        title={title}
        required={f.required}
      />
    )
  if (f.kind === "csv" || f.kind === "edi" || f.kind === "xml" || f.kind === "sheet")
    return <TextFileInput {...{ f, current, path, name, update }} />
  if (f.kind === "instant") return <TimeInput {...common} title={title} update={update} />
  if (f.kind === "bool")
    return (
      <input
        name={name}
        type="checkbox"
        checked={!!current}
        onChange={(e) => update(e.target.checked)}
      />
    )
  if (f.kind === "airport")
    return (
      <AirportField
        field={{ key: name, required: f.required }}
        value={scalar}
        draft={{}}
        update={(v) => update(v ?? "")}
      />
    )
  if (f.kind === "select")
    return (
      <select {...common} onChange={(e) => update(e.target.value)}>
        <option value="">{t("请选择", "Select")}</option>
        {f.options!.map(([k, v]) => (
          <option value={k} key={k}>
            {t(...v)}
          </option>
        ))}
      </select>
    )
  if (f.kind === "area")
    return (
      <textarea {...common} maxLength={f.maxLength} rows={3} onChange={(e) => update(e.target.value)} />
    )
  const numeric = ["int", "decimal"].includes(f.kind)
  return (
    <input
      {...common}
      type={numeric ? "number" : f.kind === "date" ? "date" : "text"}
      maxLength={f.maxLength}
      min={f.min}
      max={f.max}
      step={numeric ? 10 ** -(f.places || 0) : undefined}
      onChange={(e) =>
        update(["code", "location"].includes(f.kind) ? e.target.value.toUpperCase() : e.target.value)
      }
    />
  )
}

function LineEditor({ f, current, path, name, update }: InputProps) {
  const { t } = useLang()
  const rows = Array.isArray(current) ? current : []
  const [keys, renew] = useState(() => rows.map(() => crypto.randomUUID()))
  return (
    <div className="work-lines full" role="group" aria-label={t(...f.label)}>
      <header>
        <b>
          {t(...f.label)} · {rows.length}
        </b>
        <button
          type="button"
          className="btn tiny"
          disabled={rows.length >= Number(f.max)}
          onClick={() => {
            update([...rows, defaults(f.fields!)])
            renew((prev) => [...prev, crypto.randomUUID()])
          }}
        >
          <Plus size={14} />
          {t("添加行", "Add row")}
        </button>
      </header>
      {f.hint && <p className="hint">{t(...f.hint)}</p>}
      {rows.map((row, i) => (
        <div className="work-line" key={keys[i]}>
          <span>{i + 1}</span>
          <Fields
            fields={f.fields!}
            path={path + "."}
            prefix={name + "-" + i + "-"}
            data={row}
            change={(key, v) => update(rows.map((r, j) => (i === j ? { ...r, [key]: v } : r)))}
          />
          <button
            className="icon"
            type="button"
            aria-label={t("删除行 ", "Delete row ") + (i + 1)}
            disabled={rows.length <= Number(f.min)}
            onClick={() => {
              update(rows.filter((_, j) => i !== j))
              renew(keys.filter((_, j) => i !== j))
            }}
          >
            <Trash2 size={15} />
          </button>
        </div>
      ))}
    </div>
  )
}
export function Fields({
  fields,
  path,
  prefix = "",
  data,
  change,
}: {
  fields: Field[]
  path: string
  prefix?: string
  data: Values
  change: (name: string, v: Value) => void
}) {
  const { t } = useLang()
  return (
    <div className={"form-grid work-fields" + (prefix ? " nested" : "")}>
      {fields
        .filter((f) => !f.readonly)
        .map((f) => {
          const props = {
            f,
            current: data[f.name],
            path: path + f.name,
            name: prefix + f.name,
            update: (v: Value) => change(f.name, v),
          }
          if (f.kind === "lines") return <LineEditor key={f.name} {...props} />
          const input = <Input {...props} />
          const bool = f.kind === "bool"
          const wide =
            ["instant", "ref", "area", "csv", "xml", "sheet", "edi"].includes(f.kind) ||
            (f.kind === "select" && f.options?.some(([, phrase]) => phrase[0].length > 24))
          const control = (
            <>
              {bool && input}
              <span>
                {t(...f.label)}
                {!f.required && <small> · {t("选填", "Optional")}</small>}
              </span>
              {!bool && input}
              {f.hint && <small>{t(...f.hint)}</small>}
            </>
          )
          return f.scanner ||
            f.kind === "ref" ||
            f.kind === "instant" ||
            f.kind === "csv" ||
            f.kind === "sheet" ||
            f.kind === "edi" ||
            f.kind === "signature" ||
            f.kind === "photo" ||
            f.kind === "xml" ? (
            <div className="work-field full" key={f.name}>
              {control}
            </div>
          ) : (
            <label key={f.name} className={(wide ? "full " : "") + (bool ? "check work-check" : "")}>
              {control}
            </label>
          )
        })}
    </div>
  )
}
