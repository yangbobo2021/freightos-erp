// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, type ChangeEvent } from "react"
import { Copy, FileSpreadsheet, Plus, Trash2, Pencil } from "lucide-react"
import { useLang } from "../api"
import { categories, nameOf } from "../movement"
import { useSubmit, FormFooter, Flag } from "../ui"
import { usePortal } from "./runtime"
import { ClientFile } from "./actions"
import { columns, numbers, type Values, type Pack, strip, type Manifest } from "./packdata"
import { PackSummary } from "./packsummary"

const required = new Set(["unit", "goods", "category", "country", "package_type", "packages", "weight"])
const sizes: Record<string, number> = {
  goods: 200,
  sku: 80,
  country: 2,
  package_type: 24,
  lot: 80,
  serial: 120,
  marks: 110,
}
const requiredKeys = [
  "unit",
  "goods",
  "country",
  "category",
  "packages",
  "package_type",
  "weight",
  "net",
  "volume",
  "marks",
]
const optional = Object.keys(columns).filter((k) => !requiredKeys.includes(k))
type Check = { checksum: string; manifest: Manifest; differences: string[] }

function blank(r: Pack): Values {
  return { unit: "1", category: r.shipment.category }
}
function starting(r: Pack) {
  if (r.draft.length) return r.draft
  if (r.current) return strip(r.current.lines)
  return [blank(r)]
}
function id() {
  return crypto.randomUUID()
}
type Row = { key: string; values: Values }
function separate(values: Values[]): Row[] {
  return values.map((data) => ({ key: id(), values: data }))
}

export function PackForm({ item: r, close }: { item: Pack; close: () => void }) {
  const { t, lang } = useLang(),
    { refresh, api, notice } = usePortal(),
    path = "client/packing/" + r.id
  const [name, set] = useState(r.draft_reference ?? r.current?.reference ?? r.shipment.reference ?? "")
  const [text, note] = useState(r.draft_note ?? r.current?.note ?? "")
  const [lines, change] = useState(() => separate(starting(r)))
  const [preview, check] = useState<Check>()
  const [action, choose] = useState("submit")
  const [upload, load] = useState(false)
  const [error, tell] = useState("")
  const [imported, stage] = useState<Values[]>()
  const [num, expand] = useState(0)
  const submit = useSubmit(async (_, key) => {
    const data = {
      reference: name,
      note: text,
      lines: strip(lines.map((x) => x.values)),
      load_version: r.load_version,
    }
    if (!preview) {
      const facts = await api<Check>(path + "/preview", { data, version: r.version })
      check(facts)
      window.scrollTo({ top: 0 })
      return
    }
    await api(path, { key, version: r.version, data: { ...data, action, checksum: preview.checksum } })
    refresh()
    notice(
      action === "save" ? t("草稿已保存", "Draft saved") : t("装箱单已提交", "Packing list submitted"),
    )
    close()
    window.scrollTo({ top: 0 })
  })
  async function read(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    load(true)
    tell("")
    stage(undefined)
    e.target.value = ""
    try {
      const data = new FormData()
      data.set("file", file)
      data.set("load_version", String(r.load_version))
      const result = await api<{ lines: Values[] }>(path + "/preview", { data, version: r.version })
      stage(result.lines)
    } catch (err) {
      tell((err as Error).message)
    } finally {
      load(false)
    }
  }
  const busy = submit.busy || upload
  function row(n: number, key: string, value: string) {
    const values = { ...lines[n].values, [key]: key === "country" ? value.toUpperCase() : value }
    const dimensioned = values.length_cm || values.height_cm || values.width_cm
    if (key.endsWith("_cm") || (key === "packages" && dimensioned)) delete values.volume
    change(lines.map((item, i) => (i === n ? { ...item, values } : item)))
  }
  function add(source?: Values) {
    const data = source ? { ...source, serial: "" } : blank(r)
    expand(lines.length)
    change([...lines, ...separate([data])])
  }
  function input(n: number, key: string) {
    const values = lines[n].values
    const props = { required: required.has(key), value: values[key] ?? "", name: key + "-" + n }
    const dims = !!(values.length_cm || values.height_cm || values.width_cm)
    const numeric = numbers.includes(key)
    const count = key === "unit" || key === "packages"
    const temp = key.startsWith("temp")
    const size = key.endsWith("_cm")
    const step = count ? 1 : size || temp ? 0.01 : 0.001
    const min = temp ? -273.15 : key === "volume" ? 0 : step
    return (
      <label key={key} className={key === "goods" ? "pl-long" : ""}>
        <span>
          {nameOf(t, columns, key)}
          {props.required ? " *" : ""}
        </span>
        {key === "category" ? (
          <select {...props} onChange={(e) => row(n, key, e.target.value)}>
            {Object.keys(categories).map((k) => (
              <option key={k} value={k}>
                {nameOf(t, categories, k)}
              </option>
            ))}
          </select>
        ) : (
          <input
            {...props}
            type={numeric ? "number" : "text"}
            maxLength={sizes[key]}
            min={numeric ? min : undefined}
            step={numeric ? step : undefined}
            max={key === "unit" ? r.shipment.quantity : undefined}
            readOnly={key === "volume" && dims}
            placeholder={
              key === "volume" && dims
                ? t("按尺寸计算", "Calculated")
                : key === "country"
                  ? "CN"
                  : undefined
            }
            onChange={(e) => row(n, key, e.target.value)}
          />
        )}
      </label>
    )
  }
  return (
    <form className="portal-sheet pl-form" onSubmit={submit.run}>
      {preview ? (
        <div className="pl-review">
          <PackSummary manifest={preview.manifest} diff={preview.differences} job={r.shipment} />
          <button type="button" className="link" disabled={busy} onClick={() => check(undefined)}>
            <Pencil size={14} />
            {t("返回修改", "Edit lines")}
          </button>
          <div className="pl-choice">
            {(["submit", "save"] as const).map((k) => (
              <label key={k}>
                <input
                  type="radio"
                  name="decision"
                  value={k}
                  checked={action === k}
                  onChange={() => choose(k)}
                />
                <b>
                  {k === "save"
                    ? t("仅保存草稿", "Save draft only")
                    : t("交给货代核收", "Submit for review")}
                </b>
              </label>
            ))}
          </div>
          <small>
            {t(
              "计划资料不会登记实际装载。货代核收后可按最新运单打印标签。",
              "Plans do not record actual loading. Print labels after acceptance and waybill confirmation.",
            )}
          </small>
        </div>
      ) : (
        <fieldset className="ci-fields" disabled={busy}>
          <div className="pl-tools">
            <label>
              {t("装箱单号", "Packing reference")} *
              <input
                name="reference"
                value={name}
                required
                maxLength={120}
                onChange={(e) => set(e.target.value)}
              />
            </label>
            <p>
              {t(
                "同一行填写同种、同规格包装的合计件数与重量。输入整行体积，或在更多资料中填单件长宽高。单元序号对应本次运输计划中的箱、托或其他单元。",
                "Enter a line total for packages of equal size. Supply total volume or individual dimensions under More fields. Unit numbers identify planned containers, pallets or units.",
              )}
            </p>
            <div className="actions">
              <ClientFile
                path={"packing/template?lang=" + lang}
                name="packing.xlsx"
                title={t("下载模板", "Download template")}
              />
              <label className="btn pl-file">
                <FileSpreadsheet size={15} />
                {upload ? t("读取中", "Reading") : t("导入 XLSX / CSV", "Import XLSX / CSV")}
                <input type="file" name="upload" accept=".xlsx,.csv" onChange={read} />
              </label>
            </div>
            {error && <Flag danger>{error}</Flag>}
            {imported && (
              <div className="ci-preview">
                <b>
                  {t("已核对", "Checked")} {imported.length} {t("行", "lines")} · {imported[0].goods}
                </b>
                <div className="actions">
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      change(separate(imported))
                      expand(0)
                      stage(undefined)
                    }}
                  >
                    {t("替换表内明细", "Replace lines")}
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={lines.length + imported.length > 250}
                    onClick={() => {
                      change([...lines, ...separate(imported)])
                      expand(lines.length)
                      stage(undefined)
                    }}
                  >
                    {t("追加至末尾", "Append")}
                  </button>
                  <button type="button" className="link" onClick={() => stage(undefined)}>
                    {t("放弃导入", "Discard import")}
                  </button>
                </div>
              </div>
            )}
          </div>
          {lines.map(({ key, values }, i) => (
            <section className="pl-row" key={key}>
              <div className="actions">
                <button
                  type="button"
                  className="link"
                  aria-expanded={i === num}
                  onClick={() => expand(i === num ? -1 : i)}
                >
                  {String(i + 1).padStart(2, "0")} · {values.goods || t("包件明细", "Packed items")} / #
                  {values.unit} × {values.packages || "—"}
                </button>
                {lines.length < 250 && (
                  <button type="button" className="btn" onClick={() => add(values)}>
                    <Copy size={14} />
                    {t("复制行", "Copy")}
                  </button>
                )}
                {lines.length > 1 && (
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      change(lines.filter((x) => x.key !== key))
                      expand(Math.min(i, lines.length - 2))
                    }}
                  >
                    <Trash2 size={14} />
                    {t("移除", "Remove")}
                  </button>
                )}
              </div>
              <div hidden={i !== num} onInvalidCapture={() => expand(i)}>
                <div className="pl-grid">{requiredKeys.map((k) => input(i, k))}</div>
                <details
                  open={
                    !!(
                      values.temp_min != null ||
                      values.temp_max != null ||
                      values.length_cm ||
                      values.width_cm ||
                      values.height_cm ||
                      values.sku ||
                      values.lot ||
                      values.serial ||
                      values.category === "cold"
                    )
                  }
                >
                  <summary>
                    {t(
                      "更多资料 · 尺寸、货号、批次与温度",
                      "More fields · dimensions, SKU, lot and temperature",
                    )}
                  </summary>
                  <div className="pl-grid">{optional.map((k) => input(i, k))}</div>
                </details>
              </div>
            </section>
          ))}
          <div className="pl-tools">
            {lines.length < 250 && (
              <button type="button" className="btn" onClick={() => add()}>
                <Plus size={16} />
                {t("新增一行", "Add line")}
              </button>
            )}
            <label>
              {t("装载备注", "Packing notes")}
              <textarea
                name="note"
                rows={2}
                value={text}
                maxLength={600}
                onChange={(e) => note(e.target.value)}
              />
            </label>
          </div>
        </fieldset>
      )}
      <FormFooter
        close={close}
        busy={busy || !!imported}
        error={submit.error}
        submit={
          preview
            ? action === "save"
              ? t("保存草稿", "Save draft")
              : t("提交装箱单", "Submit list")
            : t("核对装箱单", "Check packing list")
        }
      />
    </form>
  )
}
