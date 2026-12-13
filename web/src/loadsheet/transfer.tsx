// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useId, useRef, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { ArrowRight, PackagePlus } from "lucide-react"
import { useApp, useLang } from "../api"
import { categories, nameOf } from "../movement"
import { FormFooter, Flag, Modal, Pager, useSubmit } from "../ui"
import { editable, field, lineLabel, reasons, type Check, type Detail, type Preview } from "./data"

function ConfirmRows({ plan }: { plan: Preview }) {
  const { t } = useLang()
  const [page, jump] = useState(1)
  const changes = new Set(plan.changes.map((c) => c.row))
  const size = 20
  return (
    <>
      <div className="ls-plan-heading">
        <strong>
          {plan.document} <ArrowRight size={14} />
          {plan.job}
        </strong>
        <span>
          {plan.lines.length} {t("行", "rows")} · {plan.totals.packages} {t("件", "packages")} ·{" "}
          {plan.totals.weight} kg · {plan.totals.volume} m³
        </span>
      </div>
      <p>
        {t(
          "请核实每行货类与补录内容。确认后生成货物行，单票合计和实际装运状态保持不变。",
          "Verify each cargo type and all additions. Importing creates cargo lines without changing totals or actual transport status.",
        )}
      </p>
      <div className="ls-confirm-items">
        {plan.lines.slice((page - 1) * size, page * size).map((r, i) => {
          const n = plan.rows[(page - 1) * size + i]
          return (
            <div key={n}>
              <strong>
                {lineLabel(n, t)} · {r.goods}
                {r.sku ? " · " + r.sku : ""}{" "}
                {changes.has(n) && <small className="ls-chip">{t("补录", "Added")}</small>}
              </strong>
              <span>
                {field("unit", t)} {r.unit} · {r.country} · {nameOf(t, categories, String(r.category))}
              </span>
              <span>
                {r.packages} {r.package_type} · {r.weight} kg · {r.volume} m³
              </span>
            </div>
          )
        })}
      </div>
      {plan.lines.length > size && (
        <Pager page={page} total={plan.lines.length} limit={size} onPage={jump} />
      )}
      {plan.clearance && (
        <div>
          {t("专项复核", "Special review")} · {plan.clearance}
        </div>
      )}
      <div>
        {t("核对依据", "Review reference")} · {plan.evidence}
      </div>
    </>
  )
}

function TransferDialog({
  grid,
  check,
  path,
  close,
}: {
  grid: Detail
  check: Check
  path: string
  close: () => void
}) {
  const { t, lang } = useLang(),
    { api, notice, refresh, geography } = useApp()
  const navigate = useNavigate()
  const id = useId()
  const root = useRef<HTMLFormElement>(null)
  const [ready, preview] = useState<{ data: object; plan: Preview }>()
  const gaps = editable.filter((k) => grid.missing.includes(k))
  const [custom, toggle] = useState(false)
  const submit = useSubmit(async (form, key) => {
    if (ready) {
      const applied = await api<{ shipment: number; created: number[][] }>(path + "/adopt", {
        key,
        version: check.version,
        data: { ...ready.data, digest: ready.plan.digest },
      })
      notice(
        t(
          "已转入 " + applied.created.length + " 行货物",
          "Imported " + applied.created.length + " cargo lines",
        ),
      )
      refresh()
      close()
      navigate("/shipments/" + applied.shipment + "?tab=cargo")
      return
    }
    const defaults: Record<string, string> = {},
      rows: Record<string, Record<string, string>> = {}
    for (const [name, v] of form.entries()) {
      const [n, k] = name.split(".")
      const value = String(v).trim()
      if (!k || !value) continue
      if (n === "all") defaults[k] = value
      else rows[n] = { ...rows[n], [k]: value }
    }
    const data = {
      job_version: check.job_version,
      source: grid.digest,
      defaults,
      rows,
      evidence: form.get("evidence"),
      clearance: form.get("clearance") || "",
    }
    const plan = await api<Preview>(path + "/prepare_cargo", { version: check.version, key, data })
    preview({ data, plan })
    root.current?.closest("dialog")?.scrollTo(0, 0)
  })
  const input = (k: string, n?: number) => {
    const unit = k === "unit",
      country = k === "country"
    return (
      <label key={k}>
        {field(k, t)}
        <input
          name={(n || "all") + "." + k}
          list={country ? id : undefined}
          type={unit ? "number" : "text"}
          min={unit ? 1 : undefined}
          max={unit ? check.quantity : undefined}
          maxLength={country ? 2 : k === "goods" ? 200 : 24}
          defaultValue={unit && !n && check.quantity === 1 ? 1 : undefined}
          placeholder={
            n
              ? t("沿用上方补录", "Use shared value")
              : country
                ? t("两位代码", "Two-letter code")
                : unit
                  ? "1 – " + check.quantity
                  : ""
          }
        />
      </label>
    )
  }
  return (
    <Modal
      close={close}
      locked={submit.busy}
      size="large"
      title={ready ? t("确认转入明细", "Confirm cargo lines") : t("转入货物明细", "Import cargo lines")}
    >
      <form onSubmit={submit.run} ref={root}>
        <div className="modal-body stack">
          <fieldset className="ls-inputs" hidden={!!ready} disabled={!!ready}>
            <div className="ls-plan-heading">
              <strong>
                {check.number} · {nameOf(t, categories, check.category)}
              </strong>
              <span>
                {grid.sheet} · {grid.count} {t("行", "rows")} · {t("单元数", "Units")} {check.quantity}
              </span>
            </div>
            <p>
              {t(
                "未填货类的行沿用单票货类。核对预览后，再一次性转入全部明细。",
                "Rows with no category use the shipment’s cargo type. Review the preview before importing all lines.",
              )}
            </p>
            {gaps.length > 0 && (
              <>
                <h3>{t("补齐空白", "Fill blanks")}</h3>
                <p className="hint">
                  {t(
                    "共用值只填入原件缺项，逐行补录优先。",
                    "Shared values fill blanks only. Row-specific entries take precedence.",
                  )}
                </p>
                <datalist id={id}>
                  {Object.entries(geography?.countries || {}).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v[lang]}
                    </option>
                  ))}
                </datalist>
                <div className="form-grid">{gaps.map((k) => input(k))}</div>
                <label className="check">
                  <input type="checkbox" checked={custom} onChange={(e) => toggle(e.target.checked)} />
                  {t("逐行补录", "Fill individual rows")}
                </label>
                {custom && (
                  <div className="ls-gaps">
                    {grid.lines.map((r) => {
                      const keys = gaps.filter((k) => !r.values[k])
                      return (
                        keys.length > 0 && (
                          <div key={r.row}>
                            <strong>
                              {lineLabel(r.row, t)} ·{" "}
                              {r.values.goods ||
                                r.values.sku ||
                                r.values.packages + " " + t("件", "pieces")}
                            </strong>
                            <div className="form-grid">{keys.map((k) => input(k, r.row))}</div>
                          </div>
                        )
                      )
                    })}
                  </div>
                )}
              </>
            )}
            {check.special && (
              <label>
                {t("专项复核依据", "Special review reference")}
                <em>*</em>
                <input required name="clearance" maxLength={180} />
              </label>
            )}
            <label>
              {t("核对依据", "Review reference")}
              <em>*</em>
              <input
                required
                name="evidence"
                maxLength={300}
                placeholder={t(
                  "经确认的原件版本或客户来信编号",
                  "Confirmed document revision or client reference",
                )}
              />
            </label>
          </fieldset>
          {ready && (
            <>
              <ConfirmRows plan={ready.plan} />
              <div>
                <button
                  disabled={submit.busy}
                  className="btn"
                  type="button"
                  onClick={() => preview(undefined)}
                >
                  {t("返回修改", "Edit details")}
                </button>
              </div>
            </>
          )}
        </div>
        <FormFooter
          {...submit}
          close={close}
          submit={ready ? t("确认转入", "Confirm import") : t("预览货物明细", "Preview cargo lines")}
        />
      </form>
    </Modal>
  )
}

export function Transfer({
  grid,
  check,
  path,
  edited,
}: {
  grid: Detail
  check: Check
  path: string
  edited: boolean
}) {
  const { t } = useLang()
  const [show, open] = useState(false)
  if (check.blocked.includes("role")) return null
  const blocked = check.blocked.filter((k) => k !== "review" && k !== "incomplete")
  if (blocked.length)
    return (
      <div className="ls-blocks">
        {blocked.map((k) => {
          const labels = k === "shipment" ? check.differences : k === "document" ? check.checks : []
          return (
            <span key={k}>
              {reasons[k] ? t(...reasons[k]) : k}
              {labels.length > 0 && " · " + labels.map((s) => field(s, t)).join(" / ")}
            </span>
          )
        })}
        {blocked.includes("existing") && (
          <Link className="link" to={"/shipments/" + check.job + "?tab=cargo"}>
            {t("查看货物", "View cargo")}
          </Link>
        )}
      </div>
    )
  if (check.blocked.length) return null
  if (edited)
    return (
      <Flag>
        {t("请先保存或还原当前单证，再转入货物明细。", "Save or reset this document before importing.")}
      </Flag>
    )
  return (
    <div className="ls-use">
      <span>
        {check.number} · {t("件重尺与单证、单票一致", "Totals agree with document and shipment")}
      </span>
      <button type="button" className="btn primary" onClick={() => open(true)}>
        <PackagePlus size={16} />
        {t("转入货物明细", "Import cargo lines")}
      </button>
      {show && <TransferDialog path={path} grid={grid} check={check} close={() => open(false)} />}
    </div>
  )
}
