// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { ArrowRight, Box, CircleCheck, Plus, Route, Pencil, Check } from "lucide-react"
import { useApp, useLang } from "./api"
import { ops, timestamp, money, precision } from "./labels"
import { categories, icons, modes, nameOf } from "./movement"
import { Carriage } from "./carriage"
import { Card } from "./panels"
import { Modal, FormFooter, useSubmit, Empty, Flag } from "./ui"
import type { Job, CargoLine, Leg, Draft } from "./types"
import { Picker, Sources } from "./directory/picker"
import type { Entry as DirectoryEntry } from "./directory/data"
import "./freight.css"

type Entry = CargoLine | Leg
type EditorState = { flow: "add" | "edit" | "void" | "depart" | "arrive" | "sync"; row?: Entry }
type Tab = "cargo" | "legs"
const clock = (iso: string) => timestamp(iso).replace(" ", "T")

function CargoEditor({
  job,
  tab,
  action,
  close,
}: {
  job: Job
  tab: Tab
  action: EditorState
  close: () => void
}) {
  const { api, refresh, notice, geography, workspace } = useApp()
  const { t, lang } = useLang()
  const { flow, row } = action
  const cargo = tab === "cargo",
    event = flow === "depart" || flow === "arrive"
  const [initial, assign] = useState((row || {}) as unknown as Draft)
  const currency = String(initial.currency || "")
  const places = currency ? precision(currency) : 3
  const original = row && "currency" in row ? row : null
  const unchanged = original?.currency === currency && initial.value === original?.value
  const [source, identify] = useState<DirectoryEntry>()
  function loadEntry(item?: DirectoryEntry) {
    identify(item)
    if (!item) return
    if (!cargo) {
      assign((s) => ({ ...s, carrier: item.name }))
      return
    }
    setCategory(item.category || "general")
    setDims(!!item.length_cm)
    assign((s) => ({
      ...s,
      goods: item.goods,
      sku: item.sku,
      hs_code: item.hs_code,
      country: item.country || "",
      package_type: item.package_type || "CTN",
      temp_min: item.temp_min,
      temp_max: item.temp_max,
      length_cm: item.length_cm,
      width_cm: item.width_cm,
      height_cm: item.height_cm,
      clearance_ref: "",
    }))
  }
  const legCount = job.legs.filter((l) => !l.void_reason)
  const prev = legCount.at(-1)
  const [category, setCategory] = useState(String(initial.category || job.category))
  const [dims, setDims] = useState(!!initial.length_cm)
  const headings = {
    add: cargo ? t("新增货物", "Add cargo") : t("新增分段", "Add leg"),
    edit: cargo ? t("编辑货物", "Edit cargo") : t("编辑分段", "Edit leg"),
    depart: t("登记分段启运", "Record leg departure"),
    arrive: t("登记分段到达", "Record leg arrival"),
    void: t("作废记录", "Void entry"),
    sync: t("更新单票合计", "Update shipment totals"),
  }
  const submit = useSubmit(async (form, key) => {
    let data: Draft = { shipment: job.id }
    for (const [k, v] of form.entries())
      data[k] =
        String(v).trim() ||
        (["value", "temp_min", "temp_max", "net", "planned_unit"].includes(k) ? null : "")
    let path = tab + (row ? "/" + row.id : "")
    if (flow === "sync") {
      path = "shipments/" + job.id
      data = {
        packages: job.cargo_summary.packages,
        weight: job.cargo_summary.weight,
        volume: job.cargo_summary.volume,
      }
    } else if (flow === "void") path += "/void"
    else if (event) {
      path += "/event"
      data.kind = flow
    } else if (cargo && !dims) {
      data.length_cm = null
      data.height_cm = null
      data.width_cm = null
    }
    await api(path, {
      method: flow === "edit" || flow === "sync" ? "PATCH" : "POST",
      data: source ? { ...data, references: { [cargo ? "goods" : "carrier"]: source.ref } } : data,
      key,
      version: flow === "sync" ? job.version : row?.version,
    })
    notice(t("已保存", "Saved"))
    refresh()
    close()
  })
  const input = (
    name: string,
    text: string,
    required = false,
    type = "text",
    value?: string | number,
    min?: number,
    step?: number,
  ) => {
    let val = initial[name] ?? value ?? ""
    if (type === "datetime-local" && initial[name]) val = clock(String(val))
    return (
      <label key={name}>
        <span>
          {text}
          {required && <em>*</em>}
        </span>
        <input
          name={name}
          type={type}
          required={required}
          step={step}
          min={min}
          value={String(val)}
          onChange={(e) => {
            assign({ ...initial, [name]: e.target.value })
            if (
              [
                "goods",
                "sku",
                "hs_code",
                "length_cm",
                "width_cm",
                "height_cm",
                "temp_min",
                "temp_max",
                "package_type",
                "carrier",
              ].includes(name)
            )
              identify(undefined)
          }}
        />
      </label>
    )
  }
  return (
    <Modal title={headings[flow]} locked={submit.busy} close={close} size="large">
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <div className="freight-context">
            {job.number} · {job.origin} → {job.destination} · {job.customer_name}
          </div>
          {(flow === "add" || flow === "edit") && (
            <Picker
              slot={cargo ? "goods" : "carrier"}
              customer={job.customer}
              choose={loadEntry}
              picked={source}
            />
          )}
          {event ? (
            <>
              <p className="hint">
                {(row as Leg).carrier} · {(row as Leg).service} · {workspace.time_zone}
              </p>
              {input(
                "when",
                t("实际时间", "Actual time"),
                true,
                "datetime-local",
                clock(new Date().toISOString()),
              )}
              {input("evidence", t("交接凭据", "Evidence"), true)}
            </>
          ) : flow === "void" ? (
            <label>
              {t("作废原因", "Reason")}
              <textarea required name="reason" maxLength={300} />
            </label>
          ) : flow === "sync" ? (
            <Flag>
              {t(
                "以当前有效明细更新单票的件数、毛重和体积。原报价保持不变。",
                "Apply active cargo totals to this shipment. The quote stays unchanged.",
              )}{" "}
              {job.cargo_summary.packages} · {job.cargo_summary.weight} kg · {job.cargo_summary.volume}{" "}
              m³
            </Flag>
          ) : cargo ? (
            <>
              <div className="form-grid">
                {input("goods", t("品名", "Commodity"), true, "text", job.goods)}
                <label>
                  {t("货物类型", "Cargo type")}
                  <select
                    name="category"
                    value={category}
                    onChange={(e) => {
                      setCategory(e.target.value)
                      identify(undefined)
                    }}
                  >
                    {Object.keys(categories).map((k) => (
                      <option key={k} value={k}>
                        {nameOf(t, categories, k)}
                      </option>
                    ))}
                  </select>
                </label>
                {input("sku", t("商品编码 SKU", "SKU"))}
                {input("hs_code", t("归类参考 HS", "HS reference"))}
                <label>
                  {t("原产地", "Country of origin")}
                  <em>*</em>
                  <select
                    required
                    name="country"
                    value={String(initial.country || "")}
                    onChange={(e) => {
                      assign({ ...initial, country: e.target.value })
                      identify(undefined)
                    }}
                  >
                    <option value="">{t("请选择", "Select")}</option>
                    {Object.entries(geography?.countries || {}).map(([key, v]) => (
                      <option value={key} key={key}>
                        {key} · {v[lang]}
                      </option>
                    ))}
                  </select>
                </label>
                {input("package_type", t("包装类型", "Packaging"), true, "text", "CTN")}
                {input("packages", t("件数", "Pieces"), true, "number", 1, 1)}
                {input("weight", t("总毛重 (kg)", "Gross kg"), true, "number", undefined, 0.001, 0.001)}
                {input("net", t("总净重 (kg)", "Net kg"), false, "number", undefined, 0.001, 0.001)}
                {input(
                  "planned_unit",
                  t("计划单元序号", "Planned unit number"),
                  false,
                  "number",
                  undefined,
                  1,
                )}
                {input("marks", t("唛头", "Marks"))}
                <label className="check">
                  <input
                    type="checkbox"
                    checked={dims}
                    onChange={(e) => {
                      setDims(e.target.checked)
                      identify(undefined)
                    }}
                  />
                  {t("按单件尺寸计算体积", "Calculate from piece dimensions")}
                </label>
                {!dims
                  ? input("volume", t("总体积 (m³)", "Total m³"), true, "number", undefined, 0, 0.001)
                  : ["length_cm", "width_cm", "height_cm"].map((key, i) =>
                      input(
                        key,
                        [t("长", "Length"), t("宽", "Width"), t("高", "Height")][i] + " (cm)",
                        true,
                        "number",
                        undefined,
                        0.01,
                        0.01,
                      ),
                    )}
                {input("lot", t("批次", "Lot"))}
                {input("serial", t("序列号", "Serial"))}
                <label>
                  {t("币种", "Currency")}
                  <select
                    name="currency"
                    value={currency}
                    required={initial.value != null && initial.value !== ""}
                    onChange={(e) => assign({ ...initial, currency: e.target.value })}
                  >
                    <option value="">—</option>
                    {Object.keys(geography?.currencies || {}).map((k) => (
                      <option key={k}>{k}</option>
                    ))}
                  </select>
                </label>
                {input(
                  "value",
                  t("货值", "Value") +
                    (currency
                      ? " · " +
                        currency +
                        " " +
                        places +
                        t(" 位小数", places === 1 ? " decimal" : " decimals")
                      : ""),
                  !!currency,
                  "number",
                  undefined,
                  0,
                  unchanged ? 0.001 : 10 ** -places,
                )}
                {input(
                  "temp_min",
                  t("温度下限 (°C)", "Min °C"),
                  category === "cold",
                  "number",
                  undefined,
                  -273.15,
                  0.01,
                )}
                {input(
                  "temp_max",
                  t("温度上限 (°C)", "Max °C"),
                  category === "cold",
                  "number",
                  undefined,
                  -273.15,
                  0.01,
                )}
                {input(
                  "clearance_ref",
                  t("专项复核凭据", "Special review reference"),
                  ["cold", "medical", "hazardous", "live", "valuable", "project", "special"].includes(
                    category,
                  ),
                )}
                {input("notes", t("补充说明", "Notes"))}
              </div>
            </>
          ) : (
            <>
              <Flag>
                {t(
                  "时间均按当前公司时区输入。订舱确认后分段计划锁定。",
                  "Use office time. The itinerary locks at booking.",
                )}{" "}
                {workspace.time_zone}
              </Flag>
              <div className="form-grid">
                {input("sequence", t("段序", "Sequence"), true, "number", (prev?.sequence || 0) + 1, 1)}
                <label>
                  {t("运输方式", "Mode")}
                  <select
                    name="mode"
                    defaultValue={String(
                      initial.mode || (job.mode === "multimodal" ? "road" : job.mode),
                    )}
                  >
                    {Object.keys(modes)
                      .filter((m) => m !== "multimodal")
                      .map((k) => (
                        <option key={k} value={k}>
                          {nameOf(t, modes, k)}
                        </option>
                      ))}
                  </select>
                </label>
                {input(
                  "origin",
                  t("起运地代码", "Origin code"),
                  true,
                  "text",
                  prev?.destination || job.origin,
                )}
                {input(
                  "destination",
                  t("目的地代码", "Destination code"),
                  true,
                  "text",
                  job.destination,
                )}
                {input("carrier", t("承运人", "Carrier"), true)}
                {input("service", t("运输工具及班次", "Service / Trip"), true)}
                {input(
                  "depart_at",
                  t("计划启运", "Planned departure"),
                  true,
                  "datetime-local",
                  prev ? clock(prev.arrive_at) : "",
                )}
                {input("arrive_at", t("计划到达", "Planned arrival"), true, "datetime-local")}
                {input("reference", t("交接参考号", "Handover ref."))}
              </div>
            </>
          )}
        </div>
        <FormFooter
          busy={submit.busy}
          error={submit.error}
          danger={flow === "void"}
          close={close}
          submit={flow === "add" || flow === "edit" ? undefined : t("确认", "Confirm")}
        />
      </form>
    </Modal>
  )
}

export function FreightPanel({ tab, job }: { tab: Tab; job: Job }) {
  const { workspace, geography, members } = useApp(),
    { t, lang } = useLang()
  const [action, show] = useState<EditorState>()
  const cargo = tab === "cargo",
    role = workspace.role
  const canDispatch = ops.includes(role) || role === "dispatch"
  const protectedOrder = job.carrier_orders.some(
    (r) => cargo || r.purpose === "main" || r.purpose === "leg",
  )
  const canEdit =
    !protectedOrder &&
    (cargo
      ? ["draft", "booked"].includes(job.stage) &&
        (ops.includes(role) || ["warehouse", "customs"].includes(role))
      : job.stage === "draft" && canDispatch)
  const act = (row: Entry) =>
    !row.void_reason && canEdit ? (
      <div className="actions">
        <button className="plain link" onClick={() => show({ flow: "edit", row })}>
          <Pencil size={13} />
          {t("编辑", "Edit")}
        </button>
        <button className="plain negative" onClick={() => show({ flow: "void", row })}>
          {t("作废", "Void")}
        </button>
      </div>
    ) : null
  const legs = job.legs.filter((l) => !l.void_reason)
  const sum = job.cargo_summary
  const fields = ["packages", "weight", "volume"] as const
  const mismatch = fields.some((k) => Number(job[k]) !== Number(sum[k]))
  const identity = (id: number | null) => members.find((m) => m.id === id)?.name || ""
  return (
    <>
      {!cargo && <Carriage job={job} canEdit={canDispatch} />}
      <Card
        title={
          cargo ? (
            <>
              <Box size={18} />
              {t("货物明细", "Cargo manifest")}
            </>
          ) : (
            <>
              <Route size={18} />
              {t("运输分段", "Itinerary")}
            </>
          )
        }
        actions={
          canEdit && (
            <button className="btn primary" onClick={() => show({ flow: "add" })}>
              <Plus size={16} />
              {cargo ? t("新增货物", "Add cargo") : t("新增分段", "Add leg")}
            </button>
          )
        }
      >
        <div className="stack">
          {cargo ? (
            <>
              {sum.lines > 0 && (
                <>
                  <div className="cargo-compare">
                    {fields.map((k, i) => (
                      <div key={k} data-mismatch={Number(sum[k]) !== Number(job[k])}>
                        <small>
                          {
                            [
                              t("总件数", "Packages"),
                              t("毛重 kg", "Gross kg"),
                              t("体积 m³", "Volume m³"),
                            ][i]
                          }
                        </small>
                        <b>{Number(sum[k])}</b>
                        <small>
                          {t("单票", "Shipment")} {job[k] == null ? "—" : Number(job[k])}
                        </small>
                      </div>
                    ))}
                    {mismatch ? (
                      canEdit &&
                      ops.includes(role) && (
                        <button className="btn" onClick={() => show({ flow: "sync" })}>
                          {t("更新单票合计", "Apply totals")}
                        </button>
                      )
                    ) : (
                      <span className="aligned">
                        <Check size={16} />
                        {t("合计一致", "Matched")}
                      </span>
                    )}
                  </div>
                  {mismatch && (
                    <Flag danger>
                      {t(
                        "明细总数与单票不一致，请在确认装载前处理。",
                        "Reconcile cargo and shipment totals before loading.",
                      )}
                    </Flag>
                  )}
                </>
              )}
              {!job.cargo_lines.length ? (
                <Empty>
                  {t(
                    "逐项登记货物的包装、产地、尺寸与专项凭据。",
                    "Add packaging, origin, dimensions and review references per item.",
                  )}
                </Empty>
              ) : (
                <div className="table-wrap">
                  <table className="freight-table">
                    <thead>
                      <tr>
                        {[
                          t("品名 / 批次", "Goods / Lot"),
                          t("原产地 / 归类", "Origin / HS"),
                          t("包装", "Packing"),
                          t("毛重 / 体积", "Gross / Volume"),
                          t("货值", "Value"),
                          t("核验与备注", "Review"),
                          "",
                        ].map((x) => (
                          <th key={x}>{x}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {job.cargo_lines.map((r) => (
                        <tr key={r.id} className={r.void_reason ? "inactive" : ""}>
                          <td>
                            <b>{r.goods}</b>
                            <small>
                              {nameOf(t, categories, r.category)} ·{" "}
                              {[r.sku, r.lot, r.serial].filter(Boolean).join(" / ") || "—"}
                            </small>
                            <Sources data={r.directory} />
                          </td>
                          <td>
                            {geography?.countries[r.country]?.[lang] || r.country}
                            <small>{r.hs_code}</small>
                          </td>
                          <td>
                            {r.packages} {r.package_type}
                            {r.planned_unit && (
                              <small>
                                {t("计划单元 ", "Planned unit ")}
                                {r.planned_unit}
                              </small>
                            )}
                            {r.marks && <small>{r.marks}</small>}
                            {r.length_cm && (
                              <small>
                                {[r.length_cm, r.width_cm, r.height_cm].map(Number).join(" × ")} cm
                              </small>
                            )}
                          </td>
                          <td>
                            {r.weight} kg
                            {r.net && (
                              <small>
                                {t("净重 ", "Net ")}
                                {r.net} kg
                              </small>
                            )}
                            <small>{r.volume} m³</small>
                          </td>
                          <td>{r.value ? r.currency + " " + money(r.value, r.currency) : "—"}</td>
                          <td>
                            {r.temp_min && (
                              <small>
                                {Number(r.temp_min)} – {Number(r.temp_max)} °C
                              </small>
                            )}
                            {r.clearance_ref || "—"}
                            {r.origin_document && (
                              <small>
                                <Link
                                  className="link"
                                  to={"/documents/" + r.origin_document + "?line=" + r.origin_row}
                                >
                                  {t("查看装箱原件", "Packing source")} · #{r.origin_row}
                                </Link>
                              </small>
                            )}
                            <small>{r.notes}</small>
                          </td>
                          <td>{r.void_reason || act(r)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : (
            <>
              <p className="hint">
                {job.origin} → {job.destination} · {workspace.time_zone} ·{" "}
                {legs.filter((l) => l.arrived_at).length}/{legs.length} {t("段已到达", "legs completed")}
              </p>
              {!legs.length && (
                <Empty>
                  {t(
                    "为每段选择实际承运方式和交接地点。多式联运至少包含两种方式。",
                    "Plan each carrier and handover point. Multimodal shipments need at least two modes.",
                  )}
                </Empty>
              )}
              {legs.map((row, i) => {
                const Icon = icons[row.mode]
                return (
                  <div className="transport-leg" key={row.id}>
                    <div className="leg-symbol">
                      {row.arrived_at ? <CircleCheck size={22} /> : <Icon size={22} />}
                    </div>
                    <div>
                      <h3>
                        {row.sequence}. {row.origin} <ArrowRight size={14} /> {row.destination}
                      </h3>
                      <small>
                        {nameOf(t, modes, row.mode)} · {row.carrier} · {row.service} {row.reference}
                      </small>
                      <Sources data={row.directory} />
                    </div>
                    <div>
                      <span>
                        {timestamp(row.depart_at)} → {timestamp(row.arrive_at)}
                      </span>
                      {row.departed_at && (
                        <small>
                          {t("启运", "Departed")} {timestamp(row.departed_at)} · {row.dispatch_evidence}{" "}
                          · {identity(row.departed_by)}
                        </small>
                      )}
                      {row.arrived_at && (
                        <small>
                          {t("到达", "Arrived")} {timestamp(row.arrived_at)} · {row.arrival_evidence} ·{" "}
                          {identity(row.arrived_by)}
                        </small>
                      )}
                    </div>
                    {act(row)}
                    {canDispatch &&
                      job.stage === "departed" &&
                      !row.arrived_at &&
                      !job.carrier_orders.some((r) => r.leg === row.id) &&
                      (i === 0 || legs[i - 1].arrived_at) && (
                        <button
                          className="btn"
                          onClick={() => show({ flow: row.departed_at ? "arrive" : "depart", row })}
                        >
                          {row.departed_at
                            ? t("登记分段到达", "Record arrival")
                            : t("登记分段启运", "Record departure")}
                        </button>
                      )}
                  </div>
                )
              })}
              {job.legs
                .filter((l) => l.void_reason)
                .map((l) => (
                  <p className="hint" key={l.id}>
                    {t("已作废", "Voided")} · {l.origin} → {l.destination} · {l.void_reason}
                  </p>
                ))}
            </>
          )}
        </div>
      </Card>
      {action && <CargoEditor tab={tab} job={job} action={action} close={() => show(undefined)} />}
    </>
  )
}
