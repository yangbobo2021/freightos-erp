// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { useApp, useLang, useQuery, useDebounced, queryString } from "../api"
import { Flag, FormFooter, Modal, Load, useSubmit, Status } from "../ui"
import { day, sales } from "../labels"
import { CustomerField } from "../editor"
import { modes, nameOf } from "../movement"
import { totalText } from "../prices"
import type { Page, Quote, Mail, Customer } from "../types"
import { remaining, kinds, losses, type Request, type Terms, type Deal, type Detail } from "./data"

function ProposalChoice({ item, contract }: { item: Detail; contract: boolean }) {
  const { t } = useLang()
  const [term, set] = useState("")
  const q = useDebounced(term)
  const bids = useQuery<Page<Quote>>(
    contract ? null : "quotes?" + queryString({ customer: item.customer, q, limit: 60 }),
  )
  const terms = useQuery<Terms[]>(
    contract ? "pipeline/" + item.id + "/agreements?" + queryString({ q }) : null,
  )
  const state = contract ? terms : bids
  const open = bids.data?.results.filter(
    (v) => !v.opportunity && !v.enquiry && !["won", "void"].includes(v.state),
  )
  return (
    <>
      <label>
        {contract ? t("查找专属协议", "Find an agreement") : t("查找可关联报价", "Find an offer")}
        <input
          type="search"
          maxLength={90}
          value={term}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.preventDefault()
          }}
          onChange={(e) => set(e.target.value)}
          placeholder={t("编号、承运商或地点", "Reference, carrier or location")}
        />
      </label>
      <section className="sales-options">
        {state.error || !state.data ? (
          <Load {...state} />
        ) : contract ? (
          terms.data?.length ? (
            terms.data.map((v) => (
              <label key={v.id}>
                <input
                  required
                  type="radio"
                  name="selection"
                  value={JSON.stringify({
                    contract: v.id,
                    contract_version: v.version,
                    quota_version: v.quota_version,
                    rate_version: v.rate_version,
                  })}
                />
                <span>
                  <b>
                    {v.number} · v{v.revision}　{v.carrier}
                  </b>
                  <small>
                    {v.origin} → {v.destination} · {nameOf(t, modes, v.mode)} · {t("有效至", "Until")}{" "}
                    {v.valid_until}
                  </small>
                  {v.terms}
                </span>
              </label>
            ))
          ) : (
            <Flag>
              {t(
                "未找到该客户尚未登记签约、当前有效且适用的协议版本。",
                "No unclaimed active agreement for these terms.",
              )}
            </Flag>
          )
        ) : open?.length ? (
          open.map((v) => (
            <label key={v.id}>
              <input
                required
                type="radio"
                name="selection"
                value={JSON.stringify({ quote: v.id, quote_version: v.version })}
              />
              <span>
                <b>
                  {v.number} · {v.carrier}
                </b>{" "}
                <Status value={v.state} />
                <small>
                  {v.origin} → {v.destination} · {totalText(v.totals, "sell")} · {t("有效至", "Until")}{" "}
                  {v.valid_until}
                </small>
              </span>
            </label>
          ))
        ) : (
          <Flag>
            {t(
              "没有未关联的独立报价。可按编号或承运商缩小范围。",
              "No independent offers here. Try a number or carrier.",
            )}
          </Flag>
        )}
      </section>
    </>
  )
}

export function DealForm({ request, close }: { request: Request; close: () => void }) {
  const { t } = useLang(),
    { api, members, user, notice, refresh } = useApp()
  const navigate = useNavigate()
  const { kind, item, client, source } = request
  const create = kind === "new",
    review = ["loss", "sign"].includes(kind),
    next = !review && kind !== "attach"
  const title =
    kind === "new"
      ? t("新建销售机会", "New opportunity")
      : kind === "follow"
        ? t("记录跟进", "Record follow-up")
        : nameOf(t, kinds, kind === "loss" ? "lost" : kind === "attach" ? "offer" : kind)
  const mail = useQuery<Mail>(create && source ? "inbox/" + source : null)
  const [customer, pick] = useState<number | null>(client || null)
  const assigned = mail.data?.customer || customer
  const org = useQuery<Customer>(create && assigned ? "customers/" + assigned : null)
  const [chosen, choose] = useState("")
  const rows = remaining(item)
  const submit = useSubmit(async (form, key) => {
    const data: Record<string, unknown> = Object.fromEntries(form)
    if (create) {
      const record = org.data || (assigned && (await api<Customer>("customers/" + assigned)))
      if (!record || !record.active) throw Error(t("请选择有效客户。", "Choose an active customer."))
      data.customer = record.id
      data.customer_version = record.version
      if (source) {
        if (!mail.data?.customer)
          throw Error(t("请先核实委托和客户。", "Review the enquiry and customer first."))
        data.enquiry = source
        data.enquiry_version = mail.data.version
      }
    }
    if (next) {
      data.owner = Number(data.owner)
      if (!data.target_on) data.target_on = null
      if (!create && kind !== "follow") data.kind = kind
    }
    if (review) data.alternatives = rows.map(({ id, version }) => ({ id, version }))
    if (kind === "sign" || kind === "attach") {
      if (!form.get("selection")) throw Error(t("请先选定一条记录。", "Select a record first."))
      Object.assign(data, JSON.parse(String(data.selection)))
      delete data.selection
    }
    const saved = await api<Deal>(
      item ? "pipeline/" + item.id + "/" + (next ? "follow" : kind) : "pipeline",
      { data, key, version: item?.version },
    )
    refresh()
    notice(t("已保存销售记录", "Sales record saved"))
    close()
    if (create) navigate("/pipeline/" + saved.id, { replace: true })
  })
  const owner = item?.can_follow ? item.owner : members.find((m) => m.user === user.id)?.id
  const roster = members.filter((m) => m.active && sales.includes(m.role))
  return (
    <Modal title={title} close={close} size={next ? "large" : ""} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack sales-form">
          {item && (
            <div>
              <strong>{item.title}</strong>
              <small>
                {item.customer_name} · {item.number} v{item.version}
              </small>
            </div>
          )}
          {create && source && !mail.data ? (
            <Load {...mail} />
          ) : (
            <>
              {create && (
                <>
                  {source ? (
                    <Flag>
                      {mail.data?.number} · {org.data?.name}
                    </Flag>
                  ) : (
                    <CustomerField value={customer} update={pick} />
                  )}
                  {org.error && <Flag danger>{org.error}</Flag>}
                  <div className="form-grid">
                    <label>
                      {t("机会名称", "Opportunity")}
                      <input
                        name="title"
                        maxLength={160}
                        required
                        defaultValue={mail.data?.subject.slice(0, 160)}
                      />
                    </label>
                    <label>
                      {t("需求来源", "Source")}
                      <input
                        name="source"
                        placeholder={t("转介绍、客户邮件或访谈记录", "Referral, email or visit")}
                        maxLength={200}
                        required
                        defaultValue={mail.data?.number}
                      />
                    </label>
                  </div>
                </>
              )}
              {next && (
                <>
                  {!create && (
                    <div className="form-grid">
                      {kind === "follow" && (
                        <label>
                          {t("接洽方式", "Contact type")}
                          <select name="kind" defaultValue={item?.can_follow ? "call" : "handover"}>
                            {["call", "visit", "message", "note", "handover"].map((k) => (
                              <option key={k} value={k}>
                                {t(...kinds[k])}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                      <label className="full">
                        {t("接洽记录与依据", "Outcome and evidence")}
                        <textarea name="evidence" rows={2} maxLength={1200} required />
                      </label>
                    </div>
                  )}
                  <div className="form-grid">
                    <label>
                      {t("运输方式", "Mode")}
                      <select name="mode" defaultValue={item?.mode || mail.data?.fields.mode || ""}>
                        <option value="">{t("待定", "To confirm")}</option>
                        {Object.entries(modes).map(([k, v]) => (
                          <option key={k} value={k}>
                            {t(...v)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      {t("预计出运日", "Target shipping date")}
                      <input
                        type="date"
                        name="target_on"
                        defaultValue={item?.target_on || mail.data?.fields.ready_on || ""}
                      />
                    </label>
                    <label className="full">
                      {t("运输需求", "Freight requirement")}
                      <textarea
                        name="requirement"
                        rows={3}
                        maxLength={1200}
                        defaultValue={item?.requirement || mail.data?.body.slice(0, 1200)}
                        required
                      />
                    </label>
                    <label className="full">
                      {t("服务承诺与限制", "Service commitments and exclusions")}
                      <textarea
                        name="commitment"
                        rows={2}
                        maxLength={800}
                        defaultValue={item?.commitment}
                        placeholder={t(
                          "客户确认的时限、费用范围、特殊交接要求",
                          "Confirmed deadlines, included costs or handoffs",
                        )}
                      />
                    </label>
                    <label>
                      {t("销售负责人", "Owner")}
                      <select
                        required
                        name="owner"
                        value={chosen || owner || ""}
                        onChange={(e) => choose(e.target.value)}
                      >
                        <option value="">{t("请选择", "Choose")}</option>
                        {roster.map((o) => (
                          <option key={o.id} value={o.id}>
                            {o.name || o.username}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      {t("跟进日期", "Follow-up date")}
                      <input
                        required
                        type="date"
                        name="next_on"
                        min={day()}
                        defaultValue={item && item.next_on > day() ? item.next_on : day()}
                      />
                    </label>
                    <label className="full">
                      {t("下一步", "Next step")}
                      <input
                        name="next_step"
                        maxLength={240}
                        required
                        placeholder={t(
                          "例如，向客户确认本周舱位和截单时间",
                          "Confirm space and documentation cutoff",
                        )}
                        defaultValue={item?.next_step}
                      />
                    </label>
                  </div>
                </>
              )}
              {item && (kind === "attach" || kind === "sign") && (
                <ProposalChoice item={item} contract={kind === "sign"} />
              )}
              {kind === "loss" && (
                <label>
                  {t("流失原因", "Reason for loss")}
                  <select name="reason" required>
                    <option value="">{t("请选择", "Choose")}</option>
                    {Object.entries(losses).map(([k, v]) => (
                      <option key={k} value={k}>
                        {t(...v)}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {review && (
                <>
                  {kind === "sign" && (
                    <Flag>
                      {t(
                        "仅登记协议签约。实际运输和收入由后续单票确认。",
                        "Record the agreement only. Shipments and revenue are separate.",
                      )}
                    </Flag>
                  )}
                  {rows.length > 0 && (
                    <Flag danger>
                      {t("以下备选报价将作废", "These alternatives will be voided")}
                      {rows.map((q) => (
                        <div key={q.id}>
                          {q.number} · v{q.version} · {q.carrier} · {totalText(q.totals, "sell")}
                        </div>
                      ))}
                    </Flag>
                  )}
                  <label>
                    {kind === "loss"
                      ? t("客户反馈与依据", "Customer feedback and evidence")
                      : t("签约凭据", "Signing evidence")}
                    <textarea name="evidence" required maxLength={600} rows={3} />
                  </label>
                </>
              )}
            </>
          )}
        </div>
        <FormFooter
          close={close}
          error={submit.error}
          busy={submit.busy}
          danger={kind === "loss"}
          submit={create ? t("创建机会", "Create") : review ? title : t("保存", "Save")}
        />
      </form>
    </Modal>
  )
}
