// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import { useApp, useLang, useQuery } from "../api"
import { Modal, FormFooter, Flag, useSubmit } from "../ui"
import { day, precision } from "../labels"
import { CustomerField, ShipmentField } from "../editor"
import { actions, gates, reasons, type Check, type Action, type Policy, type Gate } from "./data"

export function CreditForm({
  action,
  policy: o,
  close,
}: {
  action: Action
  policy?: Policy
  close: () => void
}) {
  const { t } = useLang(),
    { api, workspace, geography, notice, refresh } = useApp()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [customer, choose] = useState(o?.customer || Number(params.get("customer")) || null)
  const [shipment, select] = useState(Number(params.get("shipment")) || null)
  const [code, currency] = useState(o?.currency || workspace.base_currency)
  const [mode, set] = useState<Action>(action)
  const [gate, control] = useState<Gate>(params.get("gate") === "release" ? "release" : "booking")
  const creating = ["limit", "hold", "retire"].includes(mode)
  const exception = mode === "exception"
  const voting = mode === "approve" || mode === "reject"
  const label = o ? actions(t)[mode] : t("新增授信", "New facility")
  const view = useQuery<Check>(exception && shipment ? "shipments/" + shipment + "/credit" : null)
  const basis = view.data?.details?.[gate].find((x) => x.policy === o?.id)
  const save = useSubmit(async (form, key) => {
    const values = Object.fromEntries(form)
    if (creating && !customer) throw Error(t("请选择委托客户", "Choose the contracting customer"))
    if (exception && !basis?.stopped)
      throw Error(t("请先核对本票受限环节", "Check the affected job and gate"))
    const data = creating
      ? {
          ...values,
          customer,
          currency: code,
          kind: mode,
          previous: o?.id,
          ...(mode === "limit" ? { include_estimates: form.has("include_estimates") } : {}),
        }
      : exception
        ? { ...values, shipment, gate }
        : voting
          ? { ...values, approve: mode === "approve" }
          : values
    const path = "credit-controls" + (creating ? "" : "/" + o!.id + "/" + (voting ? "decide" : mode))
    const result = await api<Policy>(path, { key, version: creating ? undefined : o?.version, data })
    notice(t("已保存", "Saved"))
    close()
    refresh()
    if (creating || exception) navigate("/credit/" + result.id)
  })
  return (
    <Modal title={label} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          {o ? (
            <div>
              <b>{o.customer_name}</b>
              <p>
                {o.number} · {code} {o.job}
              </p>
            </div>
          ) : (
            <>
              <CustomerField value={customer} update={choose} />
              <div className="form-grid">
                <label>
                  {t("币种", "Currency")}
                  <select name="currency" value={code} onChange={(e) => currency(e.target.value)}>
                    {Object.keys(geography?.currencies || { [code]: true }).map((c) => (
                      <option key={c}>{c}</option>
                    ))}
                  </select>
                </label>
                <label>
                  {t("控制方式", "Control")}
                  <select name="kind" value={mode} onChange={(e) => set(e.target.value as Action)}>
                    <option value="limit">{t("授信额度", "Limit")}</option>
                    <option value="hold">{t("暂停授信", "Suspend")}</option>
                  </select>
                </label>
              </div>
            </>
          )}
          {mode === "limit" && (
            <>
              <div className="form-grid">
                <label>
                  {t("授信额度", "Credit limit")} · {code}
                  <input
                    name="ceiling"
                    type="number"
                    min={0}
                    step={10 ** -precision(code)}
                    defaultValue={o?.ceiling}
                    required
                  />
                </label>
                <label>
                  {t("逾期宽限天数", "Grace days")}
                  <input
                    name="grace_days"
                    type="number"
                    required
                    min={0}
                    max={3650}
                    defaultValue={o?.grace_days || 0}
                  />
                </label>
              </div>
              <label>
                {t("有效期至", "Valid through")}
                <input
                  type="date"
                  name="expires"
                  min={day()}
                  required
                  defaultValue={o?.expires && o.expires >= day() ? o.expires : day(90)}
                />
              </label>
              <label className="check">
                <input
                  name="include_estimates"
                  type="checkbox"
                  defaultChecked={o?.include_estimates ?? true}
                />
                {t("计入尚未开单的应收预估", "Include unbilled receivable estimates")}
              </label>
              <small>
                {t(
                  "启用后将检查名下全部业务。存在未授权币种的未结应收时需补充对应授信。",
                  "All jobs for this customer are covered. Add a facility for each currency with exposure.",
                )}
              </small>
            </>
          )}
          {mode === "hold" && (
            <Flag danger>
              {t(
                "批准后暂停该客户新订舱和交付，已有单据仍可对账。",
                "Approval places bookings and deliveries on hold. Existing invoices remain available for settlement.",
              )}
            </Flag>
          )}
          {mode === "retire" && (
            <Flag danger>
              {t(
                "停用最后一个币种将结束该客户的授信控制。仍有其他生效规则时，未覆盖币种的应收需重新办授权。",
                "Retiring the last currency ends credit control. If other facilities remain, outstanding exposure in this currency will need new authorization.",
              )}
            </Flag>
          )}
          {exception && (
            <>
              <ShipmentField value={shipment} update={select} />
              <div className="form-grid">
                <label>
                  {t("临时授权环节", "Check point")}
                  <select name="gate" value={gate} onChange={(e) => control(e.target.value as Gate)}>
                    {Object.entries(gates(t)).map(([k, v]) => (
                      <option value={k} key={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {t("授权有效期", "Valid through")}
                  <input type="date" name="expires" required min={day()} defaultValue={day()} />
                </label>
              </div>
              {shipment && view.data && (
                <Flag danger={!basis?.stopped}>
                  {basis?.stopped
                    ? reasons(basis, t) +
                      " · " +
                      code +
                      " " +
                      basis.used +
                      " · " +
                      t("本票", "Job") +
                      " " +
                      basis.job
                    : t(
                        "请确认此单票、客户与受限币种和环节一致。",
                        "Verify the job, currency, customer and gate.",
                      )}
                </Flag>
              )}
              <small>
                {t(
                  "只适用于此票和本环节。额度条件变化或占用超过本次批准范围后须重新复核。",
                  "Valid for only this job and gate. New terms or greater exposure require another review.",
                )}
              </small>
            </>
          )}
          {voting && (
            <Flag>
              {o?.reason} · {o?.evidence}
            </Flag>
          )}
          <label>
            {voting ? t("复核意见", "Decision rationale") : t("原因", "Reason")}
            <textarea name={voting ? "opinion" : "reason"} maxLength={300} required />
          </label>
          {(creating || exception) && (
            <label>
              {t("授权依据", "Supporting evidence")}
              <input name="evidence" maxLength={300} required />
            </label>
          )}
        </div>
        <FormFooter
          busy={save.busy}
          error={save.error}
          close={close}
          submit={creating || exception ? t("提交复核", "Submit for review") : label}
          danger={["revoke", "hold", "reject", "retire"].includes(mode)}
        />
      </form>
    </Modal>
  )
}
