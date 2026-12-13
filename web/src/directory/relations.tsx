// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { Plus, ScanSearch } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import type { Customer } from "../types"
import { desk, leads, timestamp } from "../labels"
import { Card as Panel } from "../panels"
import { Flag, FormFooter, Modal, Load, useSubmit } from "../ui"
import { CatalogueForm, Listing, type Change } from "./catalogue"
import { Signals } from "./party"
import type { Check, Card, Match, Directory, Terms } from "./data"

type Review =
  { left: Customer; right: Match; check?: never } | { left: Customer; check: Check; right?: never }
function Account({ value }: { value: Card }) {
  return (
    <Link className="link" to={"/customers/" + value.id}>
      {value.name} · {value.number}
    </Link>
  )
}
function Compare({ request, close }: { request: Review; close: () => void }) {
  const { api, notice, refresh } = useApp(),
    { t } = useLang()
  const { left, right, check } = request
  const [mode, set] = useState("")
  const action = check ? t("撤回结论", "Revoke decision") : t("核对单位", "Review organisations")
  const submit = useSubmit(async (form, key) => {
    const evidence = String(form.get("evidence") || "").trim()
    if (!evidence) throw Error(t("请填写核对依据。", "Enter the basis for this review."))
    const data = check
      ? { check: check.id, check_version: check.version, evidence }
      : { decision: mode, keeper: right.id, keeper_version: right.version, evidence }
    await api("customers/" + left.id + (check ? "/revoke" : "/identify"), {
      data,
      version: left.version,
      key,
    })
    refresh()
    close()
    notice(t("已记录核对结果", "Decision recorded"))
  })
  return (
    <Modal close={close} title={action} locked={submit.busy} size="large">
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          {check ? (
            <>
              <strong>
                {left.name} · {check.keeper.name}
              </strong>
              <div>
                {check.evidence}
                <small>
                  {check.by} · {timestamp(check.at)}
                </small>
              </div>
              {check.decision === "duplicate" && (
                <Flag>
                  {t("撤回后，原资料会重新启用。", "The original record will be reactivated.")}
                </Flag>
              )}
            </>
          ) : (
            <>
              <div className="registry-pair">
                {[left, right].map((item, i) => (
                  <div key={item.id}>
                    <small>
                      {i ? t("待核对单位", "Candidate") : t("当前单位", "This record")} · {item.number} v
                      {item.version}
                    </small>
                    <h3>{item.name}</h3>
                    {[
                      item.local_name,
                      item.aliases.join(" / "),
                      [item.country, item.registration].join(" ").trim(),
                      item.address,
                      item.phone,
                      item.email,
                    ]
                      .filter(Boolean)
                      .map((v, j) => (
                        <div key={j}>{v}</div>
                      ))}
                  </div>
                ))}
              </div>
              <Signals values={right.signals} />
              <label>
                {t("核对结论", "Decision")}
                <select required name="decision" value={mode} onChange={(e) => set(e.target.value)}>
                  <option value="">{t("请核实后选择", "Select after checking")}</option>
                  <option value="distinct">{t("两家不同的单位", "Separate organisations")}</option>
                  <option value="duplicate">
                    {t("重复资料，停用当前单位", "Duplicate, retire this record")}
                  </option>
                </select>
              </label>
              {mode === "duplicate" && (
                <Flag danger>
                  {t("后续业务将选用", "Future work will use")}{" "}
                  <b>
                    {right.name} · {right.number}
                  </b>
                  。
                  {t(
                    "历史单据、费用和授信保留在原单位。",
                    "Historical records, charges and credit remain on the original account.",
                  )}
                </Flag>
              )}
            </>
          )}
          <label>
            {check ? t("撤回依据", "Reason for revocation") : t("核对依据", "Review evidence")}
            <textarea name="evidence" maxLength={400} rows={3} required />
          </label>
        </div>
        <FormFooter
          busy={submit.busy}
          error={submit.error}
          close={close}
          danger={mode === "duplicate"}
          submit={check ? t("确认撤回", "Confirm revocation") : t("记录结论", "Record decision")}
        />
      </form>
    </Modal>
  )
}

export function Relations({ row }: { row: Customer }) {
  const { t } = useLang(),
    { workspace, refresh } = useApp()
  const { data, ...state } = useQuery<Directory>("customers/" + row.id + "/directory")
  const { data: meta } = useQuery<Terms>("directory/compare")
  const [review, choose] = useState<Review>()
  const [edit, open] = useState<Change>()
  const canReview = leads.includes(workspace.role)
  const canWrite = desk.includes(workspace.role) && row.active
  if (!data || data.id !== row.id) return <Load {...state} />
  const same = data.version === row.version
  const details: [string, string | undefined][] = [
    [
      t("业务角色", "Roles"),
      row.relations.map((key) => (meta?.parties[key] ? t(...meta.parties[key]) : key)).join(" · "),
    ],
    [t("登记信息", "Registration"), [row.country, row.registration].filter(Boolean).join(" · ")],
    [t("本地名称", "Local name"), row.local_name],
    [t("别名", "Aliases"), row.aliases.join(" · ")],
    [t("分组", "Groups"), row.segments.join(" · ")],
    [t("语言偏好", "Language"), row.locale],
    [t("国际号码", "International format"), row.international],
  ]
  const connections: [string, Card[]][] = [
    [t("上级单位", "Parent"), data.parent ? [data.parent] : []],
    [t("下级单位", "Subsidiaries"), data.children],
    [t("同组单位", "Shared groups"), data.peers],
    [t("指向本单位", "Retired duplicates"), data.duplicates],
  ]
  return (
    <>
      <Panel title={t("单位与关系", "Organisation and links")}>
        {data.keeper && (
          <Flag>
            {t("已确认为重复资料，新业务请使用", "Retired duplicate. For new records use")}{" "}
            <Account value={data.keeper} />
          </Flag>
        )}
        <dl className="registry-facts">
          {details.map(([k, v]) =>
            v ? (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ) : null,
          )}
          {connections.map(([k, v]) =>
            v.length ? (
              <div key={k}>
                <dt>{k}</dt>
                <dd>
                  {v.map((c) => (
                    <div key={c.id}>
                      <Account value={c} />
                    </div>
                  ))}
                </dd>
              </div>
            ) : null,
          )}
        </dl>
        {!!data.matches.length && (
          <details className="registry-compare" open={data.matches.length <= 3}>
            <summary>
              <ScanSearch size={15} />
              {t("相似单位待核对", "Possible matches")} · {data.matches.length}
            </summary>
            {data.matches.map((m) => (
              <div key={m.id}>
                <div>
                  <Account value={m} />
                  <Signals values={m.signals} />
                </div>
                {m.active && canReview && (
                  <button
                    className="btn tiny"
                    disabled={!same}
                    onClick={() => choose({ left: row, right: m })}
                  >
                    {t("核对单位", "Review")}
                  </button>
                )}
              </div>
            ))}
          </details>
        )}
        {!!data.decisions.length && (
          <details className="registry-compare ledger-history">
            <summary>
              {t("单位核对记录", "Identity reviews")} · {data.decisions.length}
            </summary>
            {data.decisions.map((d) => (
              <div key={d.id}>
                <div>
                  <Account value={d.source.id === row.id ? d.keeper : d.source} /> ·{" "}
                  {d.decision === "duplicate" ? t("重复资料", "Duplicate") : t("不同单位", "Distinct")}
                  {!d.current && (
                    <span> · {d.revoked ? t("已撤回", "Revoked") : t("资料已更新", "Superseded")}</span>
                  )}
                  <div>{d.evidence}</div>
                  <small>
                    {d.by} · {timestamp(d.at)} · {d.source.number} v{d.basis.source_version} /{" "}
                    {d.keeper.number} v{d.basis.keeper_version}
                  </small>
                  {d.revoked && (
                    <small>
                      {d.reason} · {d.revoked_by} · {timestamp(d.revoked)}
                    </small>
                  )}
                </div>
                {d.current &&
                  canReview &&
                  (d.source.id === row.id ? (
                    <button
                      className="btn tiny"
                      disabled={!same}
                      onClick={() => choose({ left: row, check: d })}
                    >
                      {t("撤回结论", "Revoke decision")}
                    </button>
                  ) : (
                    <Link className="btn tiny" to={"/customers/" + d.source.id}>
                      {t("查看原记录", "View source")}
                    </Link>
                  ))}
              </div>
            ))}
          </details>
        )}
        {!same && (
          <button className="plain link" onClick={() => refresh()}>
            {t("资料有更新，刷新后核对", "Refresh to review updated details")}
          </button>
        )}
      </Panel>
      {[true, false].map((sites) => {
        const records = sites ? data.sites : data.products
        const title = sites ? t("单位网点", "Sites") : t("常用货品", "Commodities")
        return (
          <Panel
            key={title}
            title={title}
            actions={
              <>
                <Link
                  className="link"
                  to={"/directory/" + (sites ? "sites" : "products") + "?customer=" + row.id}
                >
                  {t("查看全部", "Show all")}
                </Link>
                {canWrite && (
                  <button className="btn tiny" onClick={() => open({ sites, party: row.id })}>
                    <Plus size={14} />
                    {sites ? t("新增网点", "New site") : t("新增常用货品", "New commodity")}
                  </button>
                )}
              </>
            }
          >
            {records.length ? (
              records.map((v) => <Listing row={v} key={v.id} compact edit={open} />)
            ) : (
              <small>
                {sites
                  ? t(
                      "可保存收发货、通知或结算网点。",
                      "Save pickup, delivery, notice or billing sites.",
                    )
                  : t("可在报价、单票与货物明细中复用。", "Reuse on quotes, shipments and cargo lines.")}
              </small>
            )}
          </Panel>
        )
      })}
      {review && <Compare request={review} close={() => choose(undefined)} />}
      {edit && <CatalogueForm request={edit} close={() => open(undefined)} />}
    </>
  )
}
