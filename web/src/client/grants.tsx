// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useParams } from "react-router-dom"
import { ArrowRight, Clock3, ShieldCheck, UserPlus, X } from "lucide-react"
import { useApp, useQuery, useLang, useDebounced } from "../api"
import { day, timestamp } from "../labels"
import { Heading, Modal, FormFooter, useSubmit, Flag, Load, Spinner } from "../ui"
import { Card, Copy } from "../panels"
import type { Page, Shipment } from "../types"
import {
  labels,
  permissions,
  explain,
  limited,
  range,
  names,
  type Permission,
  type Audience,
} from "./scope"
import "./grants.css"

type JobRef = { id: number; number: string }
type Grant = {
  id: number
  version: number
  number: string
  username: string
  contact: string
  registered: string
  until: string
  expires: string | null
  status: string
  state: string
  permissions: Permission[]
  scope: Audience
  customer: number
  jobs: JobRef[]
  history: {
    action: string
    at: string
    by: string
    evidence: string
    scope: { version: number; scope: Audience; permissions: Permission[]; shipments: number[] }
  }[]
}
type Result = Grant & { token?: string }
type Entries = { customer: string; eligible: boolean; entries: Grant[] }
const states: Record<string, [string, string]> = {
  invited: ["待认领", "Invited"],
  pending: ["待核实身份", "Verify identity"],
  active: ["已开通", "Active"],
  expired: ["已过期", "Expired"],
  revoked: ["已收回", "Revoked"],
}
const actions: Record<string, [string, string]> = {
  invite: ["创建邀请", "Create invitation"],
  resend: ["重新生成邀请", "Replace invitation"],
  claim: ["客户认领", "Claimed"],
  activate: ["确认身份并开通", "Verify and activate"],
  change: ["调整授权", "Change access"],
  revoke: ["收回授权", "Revoke access"],
}

function SelectJobs({
  customer,
  selected,
  change,
}: {
  customer: number
  selected: JobRef[]
  change: (next: JobRef[]) => void
}) {
  const { t } = useLang()
  const [query, update] = useState("")
  const term = useDebounced(query)
  const data = useQuery<Page<Shipment>>(
    "shipments?customer=" + customer + "&q=" + encodeURIComponent(term),
  )
  return (
    <div className="grant-jobs">
      <div className="actions">
        {selected.map((row) => (
          <button
            type="button"
            className="btn tiny"
            key={row.id}
            onClick={() => change(selected.filter((j) => j.id !== row.id))}
          >
            {row.number}
            <X size={13} />
          </button>
        ))}
      </div>
      <label>
        {t("选择客户单票", "Select shipments")}
        <input
          type="search"
          name="search"
          value={query}
          onChange={(e) => update(e.target.value)}
          placeholder={t("单票号、分单号或客户参考", "Job, house or customer reference")}
        />
      </label>
      <div className="grant-pick">
        {data.loading ? (
          <Spinner />
        ) : data.error ? (
          <Flag danger>{data.error}</Flag>
        ) : !data.data?.results.length ? (
          <p className="hint">{t("没有匹配的单票。", "No shipments found.")}</p>
        ) : (
          data.data.results.map((j) => (
            <button
              type="button"
              key={j.id}
              disabled={selected.some((s) => s.id === j.id)}
              onClick={() => {
                change([...selected, { id: j.id, number: j.number }])
                update("")
              }}
            >
              <b>{j.number}</b>
              <span>
                {j.origin} → {j.destination}
              </span>
              <small>{j.hbl || j.reference}</small>
            </button>
          ))
        )}
      </div>
    </div>
  )
}

type Params = {
  customer: number
  name: string
  op: string
  grant?: Grant
  done: (row: Result) => void
  close: () => void
}
function EditGrant({ customer, name, op, grant, done, close }: Params) {
  const { t } = useLang(),
    { api } = useApp()
  const [rights, setRights] = useState<Permission[]>(grant?.permissions || ["track"])
  const [scope, setScope] = useState<Audience>(grant?.scope || "selected")
  const [jobs, setJobs] = useState<JobRef[]>(grant?.jobs || [])
  const edit = op === "invite" || op === "change"
  const { busy, run, error } = useSubmit(async (form, key) => {
    const data: Record<string, unknown> = { action: op, evidence: form.get("evidence") }
    if (edit)
      Object.assign(data, {
        scope,
        permissions: rights,
        until: form.get("until"),
        jobs: scope === "account" ? [] : jobs.map((j) => j.id),
      })
    if (!grant)
      Object.assign(data, { customer, contact: form.get("contact"), username: form.get("username") })
    done(
      await api<Result>("client-access" + (grant ? "/" + grant.id : ""), {
        data,
        key,
        version: grant?.version,
      }),
    )
  })
  const toggle = (p: Permission) => {
    setRights((previous) => {
      if (previous.includes(p))
        return previous.filter(
          (x) =>
            x !== p &&
            !(p === "billing" && x === "remit") &&
            !(p === "track" && (x === "documents" || x === "packing")) &&
            !(x === "extras" && (p === "track" || p === "service")),
        )
      if (p === "remit") return [...new Set<Permission>([...previous, "billing", "remit"])]
      if (p === "extras") return [...new Set<Permission>([...previous, "track", "service", "extras"])]
      if ((p === "documents" || p === "packing") && !previous.includes("track"))
        return [...previous, "track", p]
      return [...previous, p]
    })
  }
  return (
    <Modal title={t(...actions[op])} close={close} size={edit ? "large" : ""} locked={busy}>
      <form onSubmit={run}>
        <div className="modal-body stack">
          <div className="access-subject">
            <b>{name}</b>
            {grant && (
              <span>
                {grant.contact} · {grant.username}
              </span>
            )}
          </div>
          {!grant && (
            <div className="form-grid">
              <label>
                {t("客户联系人", "Customer contact")}
                <input name="contact" autoComplete="off" required maxLength={90} />
              </label>
              <label>
                {t("指定登录名或邮箱", "Reserved username or email")}
                <input name="username" autoComplete="off" required minLength={3} maxLength={120} />
              </label>
            </div>
          )}
          {edit ? (
            <>
              <div className="form-grid">
                <label>
                  {t("数据范围", "Access scope")}
                  <select
                    name="scope"
                    value={scope}
                    onChange={(e) => {
                      const next = e.target.value as Audience
                      setScope(next)
                      if (next === "selected")
                        setRights([
                          ...new Set<Permission>([
                            "track",
                            ...rights.filter((k) => limited.includes(k)),
                          ]),
                        ])
                    }}
                  >
                    {(["selected", "account"] as Audience[]).map((a) => (
                      <option key={a} value={a}>
                        {range(t, a)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {t("授权有效至", "Valid through")}
                  <input
                    type="date"
                    name="until"
                    min={day()}
                    defaultValue={grant?.until || day(90)}
                    required
                  />
                </label>
              </div>
              {scope === "selected" ? (
                <SelectJobs customer={customer} selected={jobs} change={setJobs} />
              ) : (
                <Flag>
                  {t(
                    "适用于该客户全部历史和后续业务，请逐项核实联系人职责。",
                    "Includes this customer's current and future records. Verify the contact's responsibilities.",
                  )}
                </Flag>
              )}
              <div className="access-rights">
                {(scope === "account" ? permissions : limited).map((p) => (
                  <label key={p} className="check">
                    <input
                      type="checkbox"
                      name={"can_" + p}
                      checked={rights.includes(p)}
                      disabled={scope === "selected" && p === "track"}
                      onChange={() => toggle(p)}
                    />
                    <span>
                      <b>{t(...labels[p])}</b>
                      <small>{t(...explain[p])}</small>
                    </span>
                  </label>
                ))}
              </div>
            </>
          ) : (
            grant && (
              <>
                <div>
                  <b>{range(t, grant.scope)}</b>
                  <p>{names(t, grant.permissions)}</p>
                  {grant.jobs.map((j) => j.number).join(" · ")}
                </div>
                {op === "activate" && (
                  <Flag>
                    {t("注册姓名", "Registered name")} · {grant.registered}
                    <br />
                    {t(
                      "请通过已知渠道核实实际身份、授权范围与到期日。",
                      "Verify identity, scope and expiry through a known channel.",
                    )}{" "}
                    {grant.until}
                  </Flag>
                )}
                {op === "revoke" && (
                  <Flag danger>
                    {t(
                      "该账号将无法继续访问这家客户的记录。历史操作将保留。",
                      "This account will lose access to this customer. Prior activity is retained.",
                    )}
                  </Flag>
                )}
                {op === "resend" && (
                  <Flag>
                    {t(
                      "原邀请立即失效。新链接须由你自行交给指定联系人。",
                      "The former link will expire. Give the replacement directly to the intended contact.",
                    )}
                  </Flag>
                )}
              </>
            )
          )}
          <label>
            {t("核实依据", "Authority or reason")}
            <textarea
              name="evidence"
              rows={2}
              required
              maxLength={300}
              placeholder={t(
                "例如，客户授权函编号及回访记录",
                "For example, mandate reference and verification record",
              )}
            />
          </label>
        </div>
        <FormFooter
          busy={busy}
          close={close}
          error={error}
          danger={op === "revoke"}
          submit={t(...actions[op])}
        />
      </form>
    </Modal>
  )
}

function Record({
  id,
  close,
  act,
}: {
  id: number
  close: () => void
  act: (op: string, g: Grant) => void
}) {
  const { t } = useLang()
  const q = useQuery<Grant>("client-access/" + id)
  const g = q.data
  return (
    <Modal title={t("客户访问记录", "Client access record")} close={close} size="large">
      {!g ? (
        <Load error={q.error} retry={q.retry} />
      ) : (
        <div className="modal-body stack">
          <div className="access-subject">
            <b>
              {g.contact} · {g.username}
            </b>
            <span>
              {g.number} · {t(...states[g.status])}
            </span>
          </div>
          <div className="details">
            <div>
              <dt>{t("登录账户姓名", "Account name")}</dt>
              <dd>{g.registered || "—"}</dd>
            </div>
            <div>
              <dt>{t("授权有效至", "Valid through")}</dt>
              <dd>{g.until}</dd>
            </div>
            <div>
              <dt>{t("数据范围", "Scope")}</dt>
              <dd>
                {range(t, g.scope)} {g.jobs.map((r) => r.number).join(" · ")}
              </dd>
            </div>
            <div>
              <dt>{t("已选权限", "Permissions")}</dt>
              <dd>{names(t, g.permissions)}</dd>
            </div>
          </div>
          {g.state !== "revoked" && (
            <div className="actions">
              {g.status === "pending" && (
                <button className="btn primary" onClick={() => act("activate", g)}>
                  <ShieldCheck size={16} />
                  {t("核实身份", "Verify identity")}
                </button>
              )}
              {g.state === "invited" && (
                <button className="btn" onClick={() => act("resend", g)}>
                  {t(...actions.resend)}
                </button>
              )}
              <button className="btn" onClick={() => act("change", g)}>
                {t(...actions.change)}
              </button>
              <button className="plain negative" onClick={() => act("revoke", g)}>
                {t(...actions.revoke)}
              </button>
            </div>
          )}
          <h3>{t("授权历程", "History")}</h3>
          {g.history.map((h) => (
            <div className="grant-event" key={h.scope.version}>
              <Clock3 size={15} />
              <div>
                <b>{t(...actions[h.action])}</b> · {h.by} · {timestamp(h.at)}
                <p>{h.evidence}</p>
                <small>
                  {range(t, h.scope.scope)} · {names(t, h.scope.permissions)}
                </small>
              </div>
            </div>
          ))}
        </div>
      )}
    </Modal>
  )
}

export default function Grants() {
  const { id } = useParams(),
    customer = Number(id),
    { t } = useLang(),
    { refresh, notice } = useApp()
  const result = useQuery<Entries>("client-access?customer=" + customer)
  const [current, select] = useState(0),
    [mode, setMode] = useState<{ op: string; grant?: Grant }>(),
    [created, show] = useState<Result>()
  function act(op: string, grant?: Grant) {
    select(0)
    setMode({ op, grant })
  }
  const d = result.data
  if (!d) return <Load error={result.error} retry={result.retry} />
  function done(row: Result) {
    refresh()
    setMode(undefined)
    if (row.token) show(row)
    else notice(t("授权记录已更新", "Access record updated"))
  }
  const url = created ? location.origin + "/client/#client=" + encodeURIComponent(created.token!) : ""
  return (
    <>
      <Heading
        title={t("客户门户授权", "Client access")}
        back={"/customers/" + customer}
        subtitle={d.customer}
        actions={
          <>
            <button className="btn" onClick={result.retry}>
              {t("刷新状态", "Refresh status")}
            </button>
            {d.eligible && (
              <button className="btn primary" onClick={() => act("invite")}>
                <UserPlus size={16} />
                {t("邀请客户", "Invite contact")}
              </button>
            )}
          </>
        }
      />
      <div className="stack">
        {!d.eligible && (
          <Flag>{t("请先核实客户身份及在用状态。", "Check that this is an active customer.")}</Flag>
        )}
        <Card title={t("客户联系人", "Customer contacts")}>
          <p className="hint">
            {t(
              "指定联系人认领后，请再次核对身份并开通。客户门户与员工工作空间的权限独立。",
              "Verify the contact after they claim the invitation. Client access is separate from staff access.",
            )}
          </p>
          <div className="grant-list">
            {d.entries.length ? (
              d.entries.map((g) => (
                <button type="button" key={g.id} onClick={() => select(g.id)}>
                  <div>
                    <b>{g.contact}</b>
                    <small>{g.username}</small>
                  </div>
                  <div>
                    <b>{range(t, g.scope)}</b>
                    <small>{names(t, g.permissions)}</small>
                  </div>
                  <div>
                    <b data-status={g.status}>{t(...states[g.status])}</b>
                    <small>
                      {g.expires
                        ? t("邀请到期", "Invite expires") + " · " + timestamp(g.expires)
                        : t("有效至", "Through") + " · " + g.until}
                    </small>
                  </div>
                  <ArrowRight size={16} />
                </button>
              ))
            ) : (
              <div className="grant-empty">
                {t("还没有客户授权记录。", "No contacts have been invited.")}
              </div>
            )}
          </div>
        </Card>
      </div>
      {current > 0 && <Record id={current} close={() => select(0)} act={act} />}
      {mode && (
        <EditGrant
          {...mode}
          customer={customer}
          name={d.customer}
          close={() => setMode(undefined)}
          done={done}
        />
      )}
      {created && (
        <Modal title={t("一次性客户邀请", "Single-use invitation")} close={() => show(undefined)}>
          <div className="modal-body stack">
            <b>
              {created.contact} · {created.username}
            </b>
            <p>
              {t(
                "请通过已确认的渠道将链接交给本人，关闭后无法再次查看。",
                "Give this link directly to the contact through a verified channel. It is shown only once.",
              )}
            </p>
            <label>
              {t("邀请链接", "Invitation link")}
              <textarea name="invite" readOnly rows={3} onFocus={(e) => e.target.select()} value={url} />
            </label>
            <div className="actions">
              <Copy value={url} label={t("复制邀请链接", "Copy invitation")} />
              <button className="btn primary" onClick={() => show(undefined)}>
                {t("完成", "Done")}
              </button>
            </div>
            <p className="hint">
              {t("认领截止", "Claim by")} · {timestamp(created.expires!)}
            </p>
          </div>
        </Modal>
      )}
    </>
  )
}
