// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useEffect, useRef, useId, type ReactNode } from "react"
import { useNavigate } from "react-router-dom"
import { ArrowRight, Check, ChevronDown, FileUp, Link2, Plus, Search, X } from "lucide-react"
import { queryString, useApp, useLang, useQuery, useDebounced, type FormRequest } from "./api"
import {
  day,
  documents,
  costStages,
  fields,
  money,
  nouns,
  activeStages,
  desk,
  staff,
  roles,
  type T,
} from "./labels"
import { FormFooter, Modal, Flag, Spinner, useSubmit, Lane } from "./ui"
import type { AnyRow, Customer, Consol, Shipment, Draft, Kind, Page, Rate, RateBasis } from "./types"
import { bases, modes, directions, categories, fieldLabel, nameOf, unitOptions } from "./movement"
import type { Airport } from "./types"
import { ExtraEditor, BandEditor, bands } from "./prices"
import type { Quote, Surcharge } from "./types"
import { company, incoming, toReferences, type Reuse, type Entry } from "./directory/data"
import { Profile } from "./directory/party"
import { Picker } from "./directory/picker"
import { UploadBatch, inputFiles } from "./inbound"
import { useOptions } from "./options"
import "./editor.css"

const equipment = unitOptions((zh) => zh).map(([value]) => value)
const currency = ["USD", "CNY", "EUR", "GBP", "HKD", "SGD", "AUD", "CAD", "CHF", "AED"]
const incoterm = "EXW FCA FAS FOB CFR CIF CPT CIP DAP DPU DDP".split(" ")
type Value = Draft[string]
type FieldType =
  | "text"
  | "number"
  | "money"
  | "decimal"
  | "date"
  | "email"
  | "area"
  | "choice"
  | "lookup"
  | "check"
  | "port"
type LookupKind = "customers" | "consols" | "shipments"
type Field = {
  key: string
  type?: FieldType
  required?: boolean
  label?: string
  hint?: string
  min?: number
  max?: number
  choices?: [string, string][]
  full?: boolean
  related?: LookupKind
  placeholder?: string
  locked?: boolean
}
type Props = { field: Field; value: Value; update: (value: Value) => void; draft: Draft }
const pairs = (items: string[]) => items.map((s) => [s, s] as [string, string])
const choices = (items: Record<string, [string, string]>, t: T) =>
  Object.entries(items).map(([k, s]) => [k, t(...s)] as [string, string])
const jobLink: Field = {
  key: "shipment",
  type: "lookup",
  related: "shipments",
  required: true,
  full: true,
}
const customerLink: Field = {
  key: "customer",
  type: "lookup",
  related: "customers",
  required: true,
  full: true,
}
const lane: Field[] = [
  { key: "origin", type: "port", required: true },
  { key: "destination", type: "port", required: true },
]
const box: Field = { key: "equipment", type: "choice", choices: pairs(equipment), required: true }
const units: Field = { key: "quantity", type: "number", min: 1, max: 999, required: true }
const ccy: Field = { key: "currency", type: "choice", choices: pairs(currency), required: true }
const notes: Field = { key: "notes", type: "area", full: true }
const active: Field = { key: "active", type: "check" }
const pricing: Field[] = [
  ccy,
  { key: "carrier", required: true },
  { key: "buy", type: "money", required: true },
  { key: "sell", type: "money", required: true },
  { key: "valid_until", type: "date", required: true },
]
export const checks = [
  "packages",
  "weight",
  "volume",
  "shipper",
  "consignee",
  "hbl",
  "origin",
  "destination",
]

function fieldList(
  kind: Kind,
  t: T,
  owners: [string, string][],
  draft: Draft,
  teams: [string, string][],
): Field[] {
  const profile: Field[] = [
    { key: "mode", type: "choice", required: true, choices: choices(modes, t) },
    {
      key: "direction",
      type: "choice",
      required: true,
      label: t("业务方向", "Direction"),
      choices: choices(directions, t),
    },
    ...lane,
  ]
  const cargo: Field[] = [
    { key: "category", type: "choice", choices: choices(categories, t), required: true },
    { ...box, choices: unitOptions(t, String(draft.mode)) },
  ]
  const conditions: Field[] = [
    { key: "basis", type: "choice", required: true, choices: choices(bases, t) },
    ...(draft.basis === "chargeable"
      ? [{ key: "divisor", type: "number" as const, min: 1, max: 1000000, required: true }]
      : []),
    ...(["unit", "job"].includes(String(draft.basis))
      ? []
      : [{ key: "increment", type: "decimal" as const, min: 0.001, required: true }]),
    { key: "minimum_buy", type: "money", required: true },
    { key: "minimum_sell", type: "money", required: true },
  ]
  const owner: Field = { key: "owner", type: "choice", choices: owners }
  switch (kind) {
    case "customers":
      return [
        { key: "name", required: true },
        { key: "local_name" },
        { ...customerLink, key: "parent", required: false },
        { key: "contact" },
        { key: "phone" },
        { key: "email", type: "email" },
        { key: "terms_days", type: "number", max: 365 },
        { key: "address", full: true },
        notes,
        active,
      ]
    case "rates":
      return [
        ...profile,
        ...cargo,
        { key: "transit_days", type: "number", required: true, min: 1, max: 365 },
        ...conditions,
        ...pricing,
        { key: "valid_from", type: "date", required: true },
        notes,
        active,
      ]
    case "quotes":
      return [
        customerLink,
        ...profile,
        ...cargo,
        units,
        {
          key: "weight",
          type: "decimal",
          required: ["kg", "chargeable", "wm"].includes(String(draft.basis)),
        },
        {
          key: "volume",
          type: "decimal",
          required: ["cbm", "chargeable", "wm"].includes(String(draft.basis)),
        },
        ...conditions,
        ...pricing,
        { key: "ready_on", type: "date" },
        ...(draft.rate ? [] : [{ key: "estimated_on", type: "date" as const }]),
        { key: "goods", full: true },
        {
          key: "customer_terms",
          type: "area",
          full: true,
          placeholder: t(
            "此处将出现在客户报价中。可说明服务范围、除外项和付款条件。",
            "Shown to the customer. Include coverage, exclusions and payment terms.",
          ),
        },
        { ...notes, label: t("内部备注", "Internal notes") },
      ]
    case "shipments":
      return [
        customerLink,
        ...profile,
        ...cargo,
        units,
        { key: "goods" },
        { key: "ready_on", type: "date" },
        { key: "shipper" },
        { key: "consignee" },
        { key: "packages", type: "number", min: 1 },
        { key: "weight", type: "decimal" },
        { key: "volume", type: "decimal" },
        { key: "incoterm", type: "choice", choices: pairs(incoterm) },
        { key: "consol", type: "lookup", related: "consols", full: true },
        { key: "booking" },
        { key: "direct", type: "check" },
        { key: "hbl" },
        { key: "reference" },
        owner,
        notes,
      ]
    case "consols":
      return [
        ...profile,
        { key: "carrier", required: true },
        { key: "mbl" },
        { key: "vessel", required: true },
        { key: "voyage", required: true },
        { key: "etd", required: true, type: "date" },
        { key: "eta", required: true, type: "date" },
        { key: "cutoff", type: "date" },
        notes,
      ]
    case "containers":
      return [jobLink, { key: "code", required: true, placeholder: "ABCU1234567" }, { key: "seal" }]
    case "tasks":
      return [
        { key: "title", full: true, required: true },
        { ...jobLink, required: false },
        owner,
        {
          key: "priority",
          required: true,
          type: "choice",
          choices: [
            ["normal", t("普通", "Normal")],
            ["high", t("紧急", "High")],
          ],
        },
        { key: "due_on", required: true, type: "date" },
        notes,
      ]
    case "rules":
      return [
        { key: "title", label: t("新任务标题", "Task title"), full: true, required: true },
        { key: "stage", type: "choice", choices: choices(activeStages, t), required: true },
        {
          key: "offset_days",
          type: "number",
          min: -90,
          max: 365,
          required: true,
          hint: t("0 为当天，负数为提前，正数为延后。", "Zero for same day, negative for earlier."),
        },
        {
          key: "team",
          type: "choice",
          choices: teams,
          hint: t("仅对符合团队范围的业务触发。", "The rule runs only for matching work."),
        },
        {
          ...owner,
          hint: t("未设置团队和负责人时沿用单票负责人。", "Leave both blank to inherit the job owner."),
        },
        { key: "auto_assign", type: "check", full: true },
        active,
      ]
    case "charges":
      return [
        jobLink,
        {
          key: "direction",
          type: "choice",
          required: true,
          choices: [
            ["AR", t("应收", "Receivable")],
            ["AP", t("应付", "Payable")],
          ],
        },
        { key: "item", required: true },
        { key: "cost_stage", type: "choice", choices: choices(costStages, t), required: true },
        { key: "party", required: true, full: true },
        ccy,
        { key: "amount", required: true, type: "money", min: 0.001 },
      ]
    case "inbox":
      return [
        { key: "subject", required: true, full: true },
        { key: "sender", type: "email", full: true },
        {
          key: "body",
          required: true,
          type: "area",
          full: true,
          placeholder: t("粘贴客户原文、起讫地、货量与交付要求…", "Paste customer instructions…"),
        },
      ]
    case "documents":
      return [
        jobLink,
        { key: "kind", required: true, type: "choice", choices: choices(documents, t), full: true },
      ]
    default:
      return []
  }
}

function referenceName(item: Customer | Consol | Shipment) {
  if ("name" in item) return item.name + " · " + item.number
  if ("vessel" in item) return item.number + " · " + item.vessel + " " + item.voyage + " · " + item.etd
  return item.number + " · " + item.customer_name + " · " + item.origin + " → " + item.destination
}

export function ShipmentField({
  value,
  update,
  locked = false,
  required = true,
}: {
  locked?: boolean
  required?: boolean
  value: number | null
  update: (v: number | null) => void
}) {
  return (
    <FinderField
      field={{ ...jobLink, locked, required }}
      value={value}
      update={(v) => update(v ? Number(v) : null)}
      draft={{}}
    />
  )
}
export function ConsolField({
  value,
  update,
}: {
  value: number | null
  update: (v: number | null) => void
}) {
  return (
    <FinderField
      field={{ key: "consol", related: "consols", required: true }}
      value={value}
      update={(v) => update(v ? Number(v) : null)}
      draft={{}}
    />
  )
}
export function CustomerField({
  value,
  update,
}: {
  value: number | null
  update: (n: number | null) => void
}) {
  return (
    <FinderField
      field={{ ...customerLink, required: false }}
      value={value}
      update={(v) => update(v ? Number(v) : null)}
      draft={{}}
    />
  )
}
function FinderField({ field, value, update, draft }: Props) {
  const { t } = useLang()
  const { workspace } = useApp()
  const [show, setShow] = useState(false)
  const [filter, setFilter] = useState("")
  const [quick, setQuick] = useState(false)
  const target = useRef<HTMLButtonElement>(null)
  const search = useDebounced(filter, 160)
  const holder = useRef<HTMLDivElement>(null)
  const type = field.related!
  const linked = useQuery<Customer | Consol | Shipment>(value ? type + "/" + value : null)
  const query: Draft = { q: search, limit: 20 }
  if (type === "consols") {
    query.mode = draft.mode
    query.direction = draft.direction
    query.origin = draft.origin
    query.destination = draft.destination
  }
  if (type === "shipments") query.open = 1
  if (type === "customers") query.active = true
  const options = useQuery<Page<Customer | Consol | Shipment>>(
    show && filter === search ? type + "?" + queryString(query) : null,
  )
  useEffect(() => {
    if (!show) return
    const close = (e: PointerEvent) => {
      if (!holder.current?.contains(e.target as Node)) {
        setShow(false)
        setFilter("")
      }
    }
    document.addEventListener("pointerdown", close)
    return () => document.removeEventListener("pointerdown", close)
  }, [show])
  const label = field.label || t(...fields[field.key])
  const loading = filter !== search || options.loading
  const close = () => {
    setShow(false)
    setFilter("")
    target.current?.focus()
  }
  const choices = useOptions({
    open: show,
    loading,
    label,
    rows: options.data?.results,
    choose: (option) => {
      update(option.id)
      close()
    },
    escape: close,
    onTab: close,
  })
  return (
    <div className="lookup" ref={holder}>
      <div className="lookup-label">
        {label}
        {field.required && <em>*</em>}
        {type === "customers" &&
          field.key !== "parent" &&
          !field.locked &&
          workspace.role !== "viewer" && (
            <button
              type="button"
              className="plain link"
              onClick={() => {
                setShow(false)
                setQuick(true)
              }}
            >
              <Plus size={13} />
              {t("新客户", "New customer")}
            </button>
          )}
      </div>
      <div className="lookup-value">
        <button
          type="button"
          ref={target}
          aria-expanded={show}
          aria-haspopup="listbox"
          aria-controls={show ? choices.list.id : undefined}
          aria-label={label}
          title={linked.data && referenceName(linked.data)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault()
              setShow(true)
            }
          }}
          disabled={field.locked}
          onClick={() => (show ? close() : setShow(true))}
        >
          <span className={value ? "" : "muted"}>
            {value
              ? linked.data
                ? referenceName(linked.data)
                : linked.error || "…"
              : t("搜索并选择", "Search and select")}
          </span>
          <ChevronDown size={15} />
        </button>
        {!field.locked && !!value && (
          <button
            type="button"
            className="icon"
            aria-label={t("清除选择", "Clear")}
            onClick={() => {
              update(null)
              close()
            }}
          >
            <X size={14} />
          </button>
        )}
      </div>
      {show && (
        <div className="picker">
          <div className="search-line">
            <Search size={15} />
            <input
              {...choices.input}
              autoFocus
              maxLength={160}
              value={filter}
              placeholder={t("输入名称或编号…", "Type a name or reference…")}
              onChange={(e) => setFilter(e.target.value)}
            />
          </div>
          <div className="picker-list" {...choices.list}>
            {loading ? (
              <Spinner />
            ) : choices.results?.length ? (
              choices.results.map((option, i) => (
                <button type="button" key={option.id} {...choices.item(i)}>
                  {referenceName(option)}
                  {option.id === Number(value) && <Check size={15} />}
                </button>
              ))
            ) : (
              <p role="status">{options.error || t("未找到符合条件的记录", "No matching records")}</p>
            )}
          </div>
        </div>
      )}
      {quick && (
        <Editor
          request={{ kind: "customers", stay: true, onSave: (row) => update(row.id) }}
          close={() => setQuick(false)}
        />
      )}
    </div>
  )
}

function Control(props: Props) {
  const { field: f, value, update, draft } = props
  const { t, lang } = useLang(),
    { ports, geography } = useApp()
  const listId = useId()
  const label =
    f.label ||
    (draft.mode ? fieldLabel(t, String(draft.mode), f.key) : undefined) ||
    (fields[f.key] ? t(...fields[f.key]) : f.key)
  if (f.type === "lookup") return <FinderField {...props} />
  if (f.type === "check")
    return (
      <label className="check">
        <input
          type="checkbox"
          name={f.key}
          disabled={f.locked}
          checked={!!value}
          onChange={(e) => update(e.target.checked)}
        />
        {label}
      </label>
    )
  const common = {
    required: f.required,
    disabled: f.locked,
    name: f.key,
    value: value == null ? "" : String(value),
    placeholder: f.placeholder,
  }
  const number = ["number", "decimal", "money"].includes(f.type || "")
  return (
    <label>
      <span>
        {label}
        {f.required && <em>*</em>}
      </span>
      {f.type === "choice" ? (
        <select {...common} onChange={(e) => update(e.target.value)}>
          <option value="">{t("请选择", "Select")}</option>
          {(f.key === "currency" && geography
            ? pairs(Object.keys(geography.currencies))
            : f.choices
          )?.map(([key, name]) => (
            <option value={key} key={key}>
              {name}
            </option>
          ))}
        </select>
      ) : f.type === "area" ? (
        <textarea {...common} rows={f.key === "body" ? 7 : 3} onChange={(e) => update(e.target.value)} />
      ) : f.type === "port" && draft.mode === "air" ? (
        <AirportField {...props} />
      ) : f.type === "port" ? (
        <>
          <input
            {...common}
            list={listId}
            placeholder={t("地点代码，如 CNSHA", "Location code, e.g. CNSHA")}
            pattern="[A-Za-z]{2}[A-Za-z2-9]{3}"
            maxLength={5}
            onChange={(e) => update(e.target.value.toUpperCase())}
          />
          <datalist id={listId}>
            {Object.entries(ports).map(([code, p]) => (
              <option value={code} key={code}>
                {p[lang]} · {p.en}
              </option>
            ))}
          </datalist>
          {ports[String(value)] && <small>{ports[String(value)][lang]}</small>}
        </>
      ) : (
        <input
          {...common}
          type={number ? "number" : f.type || "text"}
          min={number ? (f.min ?? 0) : undefined}
          max={f.max}
          step={f.type === "money" ? 0.001 : f.type === "decimal" ? 0.001 : undefined}
          onChange={(e) => update(e.target.value)}
        />
      )}
      {f.hint && <small>{f.hint}</small>}
    </label>
  )
}
export function ReviewFields({
  mail,
  data,
  change,
}: {
  mail: boolean
  data: Record<string, string>
  change: (data: Record<string, string>) => void
}) {
  const { t } = useLang()
  const keys = mail
    ? [
        "mode",
        "direction",
        "category",
        ...checks,
        "quantity",
        "equipment",
        "goods",
        "ready_on",
        "deliver_by",
        "incoterm",
      ]
    : checks
  return (
    <div className="form-grid">
      {keys.map((key) => {
        const f: Field = { key }
        if (key === "origin" || key === "destination") f.type = "port"
        if (key === "equipment")
          Object.assign(f, box, { required: false, choices: unitOptions(t, data.mode) })
        if (key === "mode" || key === "direction" || key === "category")
          Object.assign(f, {
            type: "choice",
            choices: choices(key === "mode" ? modes : key === "direction" ? directions : categories, t),
            label: fieldLabel(t, data.mode, key),
          })
        if (key === "ready_on" || key === "deliver_by") f.type = "date"
        return (
          <Control
            key={key}
            field={f}
            value={data[key]}
            draft={data}
            update={(v) => change({ ...data, [key]: String(v || "") })}
          />
        )
      })}
    </div>
  )
}
function defaults(kind: Kind) {
  const base: Draft = {
    valid_from: day(),
    valid_until: day(14),
    currency: "USD",
    quantity: 1,
    equipment: "40HQ",
    active: true,
    priority: "normal",
    due_on: day(),
    stage: "booked",
    offset_days: 0,
    auto_assign: false,
    terms_days: 30,
    direction: kind === "charges" ? "AR" : "export",
    ...(kind === "charges" ? { cost_stage: "unclassified" } : {}),
    mode: ["rates", "quotes", "shipments", "consols"].includes(kind) ? "ocean" : undefined,
    category: "general",
    basis: "unit",
    increment: "1",
    divisor: 6000,
    minimum_buy: "0",
    minimum_sell: "0",
    direct: false,
    kind: "packing",
  }
  if (kind === "documents") base.kind = "packing"
  return base
}
function readOnly(request: FormRequest, key: string) {
  const { kind, edit, initial } = request
  if (
    kind === "quotes" &&
    key === "customer" &&
    (initial?.opportunity || initial?.revision_of || (edit as Quote | undefined)?.opportunity)
  )
    return true
  if (initial?.shipment && key === "shipment" && request.stay) return true
  if (!edit) return false
  if (key === "shipment") return true
  if (
    kind === "tasks" &&
    "managed" in edit &&
    (edit.managed || edit.team) &&
    ["owner", "due_on", "priority", "title"].includes(key)
  )
    return true
  if (
    kind === "consols" &&
    (edit as Consol).shipment_count > 0 &&
    ["cutoff", "etd", "eta", "mode", "direction", "origin", "destination"].includes(key)
  )
    return true
  if (kind !== "shipments") return false
  const job = edit as Shipment
  const stage = job.itinerary.indexOf(job.stage)
  if (stage >= 1 && ["consol", "booking", "direct"].includes(key)) return true
  if (stage >= 2 && ["packages", "volume", "weight", "goods"].includes(key)) return true
  if (stage >= job.itinerary.indexOf("departed") && key === "hbl") return true
  return (
    !!(stage || job.quote) &&
    [
      "customer",
      "origin",
      "destination",
      "quantity",
      "equipment",
      "category",
      "mode",
      "direction",
    ].includes(key)
  )
}

export function rateDraft(r: RateBasis): Draft {
  return {
    rate: r.id,
    contract: r.contract?.number || "",
    contractFees: JSON.stringify(r.contract?.extras || []),
    lockedFees: r.contract?.extras.length || 0,
    ...(r.contract?.customer
      ? { customer: r.contract.customer, contractCustomer: true }
      : { contractCustomer: false }),
    mode: r.mode || "ocean",
    direction: r.direction || "export",
    category: r.category || "general",
    basis: r.basis || "unit",
    increment: r.increment || "1",
    divisor: r.divisor || 6000,
    band_data: JSON.stringify(r.breaks || []),
    minimum_buy: r.minimum_buy || "0",
    minimum_sell: r.minimum_sell || "0",
    rate_version: r.version,
    origin: r.origin,
    destination: r.destination,
    equipment: r.equipment,
    carrier: r.carrier,
    currency: r.currency,
    buy: r.buy,
    sell: r.sell,
    valid_until: r.valid_until,
  }
}
function MatchingRates({ draft, set }: { draft: Draft; set: (d: Draft) => void }) {
  const { t } = useLang()
  const response = useQuery<Page<Rate>>(
    draft.origin &&
      draft.destination &&
      String(draft.origin).length === 5 &&
      String(draft.destination).length === 5
      ? "rates?" +
          queryString({
            origin: draft.origin,
            destination: draft.destination,
            equipment: draft.equipment,
            mode: draft.mode,
            direction: draft.direction,
            category: draft.category,
            customer: draft.customer || undefined,
            current: 1,
            limit: 8,
          })
      : null,
  )
  if (!response.data?.count) return null
  return (
    <div className="rate-list">
      <h3>{t("可用运价", "Available rates")}</h3>
      {response.data.results.map((r) => (
        <button type="button" key={r.id} onClick={() => set({ ...draft, ...rateDraft(r) })}>
          <span>
            {r.carrier} · {nameOf(t, bases, r.basis)} · {r.transit_days}
            {t(" 天", " days")}
            {r.contract && (
              <>
                {" "}
                · {r.contract.number} · {t("余量", "Remaining")} {r.contract.remaining}
              </>
            )}
          </span>
          <strong>
            {r.currency} {money(r.buy, r.currency)} <ArrowRight size={13} /> {money(r.sell, r.currency)}
          </strong>
        </button>
      ))}
    </div>
  )
}

export function Editor({ request, close }: { request: FormRequest; close: () => void }) {
  const { api, notice, refresh, members, geography } = useApp(),
    { t } = useLang()
  const { kind, edit, initial } = request
  const [draft, set] = useState<Draft>(
    () =>
      ({
        ...defaults(kind),
        ...(kind === "customers" ? incoming(edit as Customer | undefined) : {}),
        ...initial,
        ...edit,
        ...(edit && "contract_snapshot" in edit && edit.contract_snapshot?.quota
          ? {
              contract: edit.contract_snapshot.number,
              lockedFees: edit.contract_snapshot.extras_count || 0,
              contractCustomer: !!edit.contract_snapshot.customer,
            }
          : {}),
        ...(edit && "breaks" in edit ? { band_data: JSON.stringify(edit.breaks) } : {}),
      }) as Draft,
  )
  const [references, select] = useState<Reuse>({})
  const [lookupIssue, showIssue] = useState("")
  function applyReference(slot: string, item?: Entry) {
    showIssue("")
    if (
      item &&
      slot === "goods" &&
      String(item.category) !== String(draft.category) &&
      (readOnly(request, "category") || (kind === "quotes" && draft.rate))
    ) {
      showIssue(t("所选货品与已锁定的货类不符。", "This item does not match the locked cargo category."))
      return
    }
    select((existing) => {
      const next = { ...existing }
      if (item) next[slot] = item
      else delete next[slot]
      return next
    })
    if (item)
      set((s) => ({
        ...s,
        [slot]: slot === "customer" ? item.id : slot === "goods" ? item.goods : item.name,
        ...(slot === "goods" ? { category: item.category } : {}),
      }))
  }
  const [extras, setExtras] = useState<Surcharge[]>(
    edit && "surcharges" in edit ? edit.surcharges : JSON.parse(String(initial?.contractFees || "[]")),
  )
  const [batch, setBatch] = useState(kind === "inbox" && request.enquiryFiles === true)
  const [camera, capture] = useState(!!request.camera)
  const [fileMode, fileToggle] = useState(kind === "documents")
  const navigate = useNavigate()
  const fileInput = kind === "inbox" || kind === "documents"
  const teams = useQuery<{
    teams: Array<{ id: number; name: string; types: string[]; active: boolean }>
  }>(kind === "rules" ? "teams?simple=1" : null)
  const controls = fieldList(
    kind,
    t,
    members
      .filter((m) => m.active && (kind === "shipments" ? desk : staff).includes(m.role))
      .map((m) => [String(m.id), initial?.checkpoint ? m.name + " · " + t(...roles[m.role]) : m.name]),
    draft,
    (teams.data?.teams || [])
      .filter(
        (s) =>
          Number(draft.team) === s.id || (s.active && (!s.types.length || s.types.includes("event"))),
      )
      .map((s) => [String(s.id), s.name]),
  )
  if (kind === "tasks" && initial?.checkpoint) {
    const owner = controls.find((c) => c.key === "owner")
    if (owner) owner.required = true
  }
  if (kind === "documents" && !fileMode)
    controls.push(
      { key: "filename", full: true },
      {
        key: "text",
        label: t("原始单证内容", "Original text"),
        type: "area",
        required: true,
        full: true,
      },
    )
  const list =
    kind === "inbox" && batch
      ? controls.map((f) => ({ ...f, required: false }))
      : kind === "inbox" && fileMode
        ? []
        : controls
  const submit = useSubmit(async (form, key) => {
    const body: Draft = {}
    for (const field of list) {
      const value = draft[field.key]
      if (field.required && (value === null || value === undefined || value === ""))
        throw Error(t("请填写", "Required · ") + t(...fields[field.key]))
      if (readOnly(request, field.key) && edit) continue
      body[field.key] =
        value == null || value === ""
          ? ["date", "number", "decimal", "lookup"].includes(field.type || "") ||
            ["owner", "team"].includes(field.key)
            ? null
            : ""
          : value
    }
    if (kind === "tasks" && initial?.followup) body.followup = initial.followup
    if (kind === "tasks" && initial?.checkpoint) body.checkpoint = initial.checkpoint
    if (kind === "quotes") {
      body.rate = draft.rate || null
      if (draft.rate && draft.rate_version) body.rate_version = draft.rate_version
      if (!edit && initial?.revision_of) {
        body.revision_of = initial.revision_of
        body.revision_version = initial.revision_version
      }
      if (!edit && initial?.opportunity) {
        body.opportunity = initial.opportunity
        body.opportunity_version = initial.opportunity_version
      }
      if (!edit && initial?.enquiry) {
        body.enquiry = initial.enquiry
        body.enquiry_version = initial.enquiry_version
      }
    }
    let payload: object | FormData = kind === "quotes" ? { ...body, surcharges: extras } : body
    if (kind === "quotes" || kind === "rates") payload = { ...payload, breaks: bands(draft) }
    if (kind === "inbox" && batch) {
      const data = new FormData()
      for (const file of inputFiles(form, t, true)) data.append("file", file)
      Object.entries(body).forEach(([k, v]) => {
        if (v) data.append(k, String(v))
      })
      payload = data
    } else if (fileInput && fileMode) {
      const file = form.get("file")
      if (!(file instanceof File) || file.size === 0 || file.size > 8 * 1024 * 1024)
        throw Error(t("请选择 8 MB 以内的文件。", "Select a file up to 8 MB."))
      const data = new FormData()
      Object.entries(body).forEach(([k, v]) => {
        if (v != null) data.append(k, String(v))
      })
      data.append("file", file)
      payload = data
    }
    if (kind === "customers") payload = { ...payload, ...company(draft) }
    if (Object.keys(references).length) payload = { ...payload, references: toReferences(references) }
    const row = await api<AnyRow>(kind + (edit ? "/" + edit.id : ""), {
      data: payload,
      key,
      method: edit ? "PATCH" : "POST",
      version: edit?.version,
    })
    notice(t("已保存", "Saved"))
    refresh()
    close()
    request.onSave?.(row)
    if (!request.stay && !edit)
      navigate("/" + (request.rfq && kind === "inbox" ? "rfqs" : kind) + "/" + row.id)
  })
  const update = (key: string, value: Value) => {
    if (references[key] || key === "category" || key === "customer")
      select((current) => {
        const out = { ...current }
        delete out[key]
        if (key === "category" || (key === "customer" && out.goods?.customer_id)) delete out.goods
        return out
      })
    set((prev) => {
      const next = { ...prev, [key]: value }
      if (["mode", "direction", "origin", "destination"].includes(key)) next.consol = null
      if (key === "mode") {
        next.equipment =
          {
            air: "LOOSE",
            ocean: "40HQ",
            road: "FTL",
            rail: "WAGON",
            river: "BULK",
            parcel: "PIECE",
            multimodal: "PALLET",
          }[String(value)] || ""
        next.basis = value === "air" ? "chargeable" : "unit"
        next.increment = value === "air" ? "0.5" : "1"
      }
      if (key === "direct" && value) next.hbl = ""
      if (key === "team") {
        if (value) next.owner = null
        else next.auto_assign = false
      }
      return next
    })
  }
  const title = edit
    ? t("编辑", "Edit ") + t(...nouns[kind])
    : fileInput
      ? kind === "documents"
        ? t("上传单证", "Upload document")
        : request.rfq
          ? t("新建询价", "New enquiry")
          : t("导入委托", "Import enquiry")
      : t("新建", "New ") + t(...nouns[kind])
  return (
    <Modal
      title={title}
      close={close}
      locked={submit.busy}
      size={["shipments", "quotes", "customers"].includes(kind) ? "large" : ""}
    >
      <form
        onSubmit={(e) => {
          e.stopPropagation()
          void submit.run(e)
        }}
      >
        <div className="modal-body stack">
          {teams.error && <Flag danger>{teams.error}</Flag>}
          {!!initial?.revision_of && (
            <Flag>
              {t(
                "按客户反馈重新核价，保存后需重新审批。",
                "Reprice against the customer reply. The new quote requires approval.",
              )}
            </Flag>
          )}
          {(!!initial?.followup || !!initial?.checkpoint) && (
            <Flag>
              {t(
                "这是一份跟进草稿。请确认负责人、日期及说明后保存。",
                "Review the assignee, date and details before creating the task.",
              )}
            </Flag>
          )}
          {fileInput && (
            <div className="switcher">
              {[false, true].map((mode) => (
                <button
                  key={String(mode)}
                  className={!batch && fileMode === mode ? "chosen" : ""}
                  type="button"
                  onClick={() => {
                    setBatch(false)
                    fileToggle(mode)
                  }}
                >
                  {mode
                    ? kind === "inbox"
                      ? t("导入 .eml", "Import .eml")
                      : t("上传文件", "Upload file")
                    : t("粘贴文本", "Paste text")}
                </button>
              ))}
              {kind === "inbox" && (
                <button
                  type="button"
                  className={batch ? "chosen" : ""}
                  onClick={() => {
                    setBatch(true)
                    fileToggle(false)
                  }}
                >
                  {t("导入文件", "Upload files")}
                </button>
              )}
            </div>
          )}
          {batch && (
            <>
              <UploadBatch />
              <small>
                {t(
                  "可选填来信信息。文件将归入同一份委托。",
                  "Mail details are optional. All files will belong to one enquiry.",
                )}
              </small>
            </>
          )}
          {kind === "consols" && edit && (edit as Consol).shipment_count > 0 && (
            <Flag>
              {t(
                "此集运已关联单票，调整日期请在详情中预览改期。",
                "Use Reschedule to review date changes on linked shipments.",
              )}
            </Flag>
          )}
          {kind === "quotes" && !!draft.rate && (
            <div className="linked-rate">
              <Link2 size={15} />
              <Lane from={String(draft.origin)} to={String(draft.destination)} />
              <b>{draft.carrier}</b>
              {draft.contract && (
                <small>
                  {t("协议", "Contract")} · {draft.contract}
                </small>
              )}
              <button
                type="button"
                className="plain link"
                onClick={() => {
                  setExtras((x) => x.slice(Number(draft.lockedFees || 0)))
                  set({ ...draft, rate: null, contract: "", contractCustomer: false, lockedFees: 0 })
                }}
              >
                {t("切换手动报价", "Use manual prices")}
              </button>
            </div>
          )}
          <div className="form-grid">
            {list.map((f) => {
              const locked =
                readOnly(request, f.key) ||
                (kind === "rules" &&
                  ((f.key === "owner" && !!draft.team) || (f.key === "auto_assign" && !draft.team))) ||
                (f.key === "hbl" && !!draft.direct) ||
                (kind === "quotes" &&
                  !!draft.rate &&
                  [
                    "carrier",
                    "origin",
                    "destination",
                    "currency",
                    "equipment",
                    "buy",
                    "mode",
                    "direction",
                    "category",
                    "basis",
                    "increment",
                    "divisor",
                    "minimum_buy",
                    "minimum_sell",
                    ...(bands(draft).length || draft.contract ? ["sell"] : []),
                    ...(draft.contractCustomer ? ["customer"] : []),
                  ].includes(f.key))
              return (
                <div key={f.key} className={f.full ? "full" : ""}>
                  <Control
                    field={{
                      ...f,
                      locked,
                      label:
                        f.label || (draft.mode ? fieldLabel(t, String(draft.mode), f.key) : undefined),
                    }}
                    value={draft[f.key]}
                    update={(value) => update(f.key, value)}
                    draft={draft}
                  />
                  {!locked &&
                    ["rates", "quotes", "shipments", "consols", "charges"].includes(kind) &&
                    ["carrier", "party", "shipper", "consignee", "goods", "customer"].includes(f.key) &&
                    (f.key !== "customer" || !!draft.customer) && (
                      <Picker
                        slot={f.key}
                        customer={Number(draft.customer) || null}
                        picked={references[f.key]}
                        choose={(v) => applyReference(f.key, v)}
                      />
                    )}
                </div>
              )
            })}
            {lookupIssue && <Flag danger>{lookupIssue}</Flag>}
            {kind === "customers" && (
              <Profile
                draft={draft}
                update={update}
                pick={async (id) => {
                  try {
                    const match = await api<Customer>("customers/" + id)
                    if (!match.active) throw new Error(t("资料已停用。", "Record is inactive."))
                    close()
                    request.onSave?.(match)
                    if (!request.stay) navigate("/customers/" + id)
                  } catch (e) {
                    showIssue((e as Error).message)
                  }
                }}
              />
            )}
          </div>
          {kind === "documents" && fileMode && (
            <div className="actions">
              <button
                className="btn"
                type="button"
                aria-pressed={camera}
                onClick={() => capture(!camera)}
              >
                {camera ? t("改用已有文件", "Use existing file") : t("用相机拍照", "Use camera")}
              </button>
              {camera && (
                <span>
                  {t(
                    "请拍全四角，留意金额、件数和单位。",
                    "Keep all corners, amounts, quantities and units visible.",
                  )}
                </span>
              )}
            </div>
          )}
          {fileInput && fileMode && (
            <label className="upload">
              <FileUp size={20} />
              {kind === "documents"
                ? t("支持 PDF、XLSX、TXT、CSV、PNG、JPEG", "PDF, XLSX, TXT, CSV, PNG, JPEG")
                : t("邮件与具名附件", "Email and named attachments")}{" "}
              · 8 MB
              {kind === "documents" && draft.kind === "other" && (
                <small>
                  {t(
                    "航空声明可上传单票 JSON-LD，最多六万字符。",
                    "Single-job air declarations also accept JSON-LD up to 60,000 characters.",
                  )}
                </small>
              )}
              <input
                required
                type="file"
                name="file"
                key={camera ? "camera" : "file"}
                capture={camera ? "environment" : undefined}
                accept={
                  camera
                    ? "image/jpeg,image/png"
                    : kind === "inbox"
                      ? ".eml"
                      : ".pdf,.xlsx,.txt,.csv,.png,.jpg,.jpeg" +
                        (draft.kind === "other" ? ",.jsonld" : "")
                }
              />
            </label>
          )}
          {["quotes", "rates"].includes(kind) && ["kg", "chargeable"].includes(String(draft.basis)) && (
            <BandEditor draft={draft} set={(items) => update("band_data", JSON.stringify(items))} />
          )}
          {kind === "quotes" && !draft.rate && (
            <MatchingRates
              draft={draft}
              set={(next) => {
                set(next)
                select((old) =>
                  Object.fromEntries(
                    Object.entries(old).filter(
                      ([key, r]) =>
                        key !== "carrier" && (key !== "goods" || r.category === next.category),
                    ),
                  ),
                )
                setExtras((x) => [...JSON.parse(String(next.contractFees || "[]")), ...x])
              }}
            />
          )}
          {kind === "quotes" && (
            <ExtraEditor
              draft={draft}
              currencies={geography ? Object.keys(geography.currencies) : currency}
              items={extras}
              set={setExtras}
            />
          )}
          {kind === "charges" && (
            <Flag>
              {t(
                "费用将作为预估记录保存。登记账单后可核销。",
                "Saved as an estimate. Record an invoice before settlement.",
              )}
            </Flag>
          )}
        </div>
        <FormFooter busy={submit.busy} close={close} error={submit.error} />
      </form>
    </Modal>
  )
}

export interface Input {
  choices?: [string, string][]
  key: string
  label?: string
  type?: "text" | "date" | "number" | "area" | "password"
  hint?: string
  optional?: boolean
  initial?: string
  min?: number
  max?: number | string
}
export interface Operation {
  title: string
  path: string
  version?: number
  inputs?: Input[]
  values?: Draft
  body?: ReactNode
  danger?: boolean
  submit?: string
  onSuccess?: (row: AnyRow) => void
}
export function ActionForm({ action, close }: { action: Operation; close: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp()
  const submit = useSubmit(async (form, key) => {
    const row = await api<AnyRow>(action.path, {
      version: action.version,
      key,
      data: { ...action.values, ...Object.fromEntries(form) },
    })
    refresh()
    notice(t("操作已完成", "Done"))
    close()
    action.onSuccess?.(row)
  })
  return (
    <Modal title={action.title} size="compact" close={close} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          {action.body}
          {action.inputs?.map((input) => (
            <label key={input.key}>
              {input.label || t(...fields[input.key])}
              {input.choices ? (
                <select name={input.key} required={!input.optional} defaultValue={input.initial}>
                  {input.choices.map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              ) : input.type === "area" ? (
                <textarea
                  name={input.key}
                  required={!input.optional}
                  maxLength={300}
                  defaultValue={input.initial}
                />
              ) : (
                <input
                  name={input.key}
                  required={!input.optional}
                  type={input.type || "text"}
                  defaultValue={input.initial}
                  min={input.min}
                  max={input.max}
                  step={input.type === "number" ? 0.001 : undefined}
                />
              )}
              {input.hint && <small>{input.hint}</small>}
            </label>
          ))}
        </div>
        <FormFooter
          busy={submit.busy}
          close={close}
          error={submit.error}
          danger={action.danger}
          submit={action.submit || t("确认", "Confirm")}
        />
      </form>
    </Modal>
  )
}

export function AirportField({ field, value, update }: Props) {
  const { t, lang } = useLang()
  const id = useId()
  const code = String(value || "")
  const query = useDebounced(code, 150)
  const list = useQuery<Airport[]>("airports?q=" + encodeURIComponent(query))
  const match = list.data?.find((a) => a.iata === code || a.code === code)
  return (
    <>
      <input
        type="text"
        name={field.key}
        disabled={field.locked}
        required={field.required}
        value={code}
        placeholder={t("三字码或城市，如 PVG", "Airport code or city, e.g. PVG")}
        list={id}
        autoComplete="off"
        pattern="([A-Za-z]{3}|[A-Za-z]{2}[A-Za-z2-9]{3})"
        onChange={(e) => update(e.target.value.toUpperCase())}
        onBlur={() => {
          if (match) update(match.code)
        }}
      />
      <datalist id={id}>
        {list.data?.map((a) => (
          <option key={a.code} value={a.code}>
            {a.iata} · {a[lang]} · {a.city}
          </option>
        ))}
      </datalist>
      {match && (
        <small>
          {match.iata} · {match[lang]} · {match.time_zone}
        </small>
      )}
    </>
  )
}
