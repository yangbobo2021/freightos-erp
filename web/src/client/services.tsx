// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useParams, useNavigate } from "react-router-dom"
import { Plus, ChevronRight, MessagesSquare, ClipboardList, FileText } from "lucide-react"
import { useLang } from "../api"
import { money, day, timestamp } from "../labels"
import { nameOf, type Vocabulary } from "../movement"
import { useSubmit, Modal, FormFooter, Empty, Load, Flag } from "../ui"
import { usePortal, useClientData } from "./runtime"
import { PageTitle, SearchField, Views, Filter, Reset, Pages, useFilters, type Listing } from "./listing"
import { Action } from "./actions"
import { paperStates, paperKinds } from "./papers"
import "./services.css"

const path = "/client/services"
const kinds: Vocabulary = {
  question: ["业务查询", "Question"],
  change: ["委托变更", "Request a change"],
  information: ["资料补充", "Additional information"],
  issue: ["异常与投诉", "Problem or complaint"],
  extra: ["追加服务", "Extra service"],
}
const states: Vocabulary = {
  new: ["待受理", "Submitted"],
  waiting: ["待我补充", "Information needed"],
  file: ["待交原件", "Document needed"],
  receipt: ["核收中", "Checking receipt"],
  filing: ["单证复核中", "Reviewing document"],
  pricing: ["核价中", "Pricing"],
  sent: ["待我确认报价", "Review offer"],
  accepted: ["待安排", "Accepted"],
  working: ["办理中", "In progress"],
  delivered: ["待我验收", "Review result"],
  disputed: ["返工中", "Follow-up requested"],
  confirming: ["已验收待复核", "Receipt pending verification"],
  done: ["已完成", "Completed"],
  declined: ["已拒绝", "Declined"],
  void: ["已撤回", "Withdrawn"],
}
const events: Vocabulary = {
  message: ["留言", "Message"],
  ask: ["补充问题", "Information requested"],
  reply: ["回复补充", "Information supplied"],
  deliver: ["办理结果", "Service result"],
  dispute: ["异议", "Dispute"],
  client_accept: ["验收", "Receipt"],
  void: ["撤回", "Withdrawal"],
  accept: ["接受报价", "Offer accepted"],
  decline: ["拒绝报价", "Offer declined"],
  change: ["要求调整", "Revision requested"],
}
const prices: Vocabulary = {
  sent: ["待决定", "Awaiting decision"],
  accepted: ["接受", "Accepted"],
  declined: ["已拒绝", "Declined"],
  superseded: ["已失效", "Superseded"],
  fulfilled: ["已履约", "Fulfilled"],
  void: ["已终止", "Withdrawn"],
}
const views: Vocabulary = {
  all: ["全部", "All"],
  action: ["待我处理", "My turn"],
  open: ["处理中", "Open"],
  closed: ["已结束", "Closed"],
}

type RecordInfo = { id: number; number: string }
type Job = RecordInfo & { version: number; stage: string }
type Row = RecordInfo & {
  version: number
  subject: string
  reference: string
  shipment: RecordInfo | null
  state: string
  kind: string
  due: string
  action: boolean
  updated: string
  created: string
}
type Message = {
  id: number
  at: string
  kind: string
  client: boolean
  text: string
  revision?: number
  decision?: string
}
type Price = { currency: string; sell: string }
type Offer = {
  digest: string
  status: string
  active: boolean
  available: boolean
  published: string
  copy: {
    case: string
    customer: string
    shipment: string
    scope: string
    included: boolean
    valid_until: string
    revision: number
    lines: (Price & { item: string })[]
    totals: Price[]
  }
}
type Detail = Row & {
  papers: (RecordInfo & { kind: string; due: string; revision: number; state: string })[]
  request: string
  open: boolean
  messages: Message[]
  offers: Offer[]
  delivered: string | null
  resolved: string | null
}

function Create({ job, close }: { job?: Job; close: () => void }) {
  const { t } = useLang(),
    { grant, api, refresh, notice } = usePortal(),
    go = useNavigate()
  const [kind, choose] = useState("question")
  const send = useSubmit(async (form, key) => {
    const data = { ...Object.fromEntries(form), shipment: job?.id }
    const r = await api<RecordInfo>("client/services", { data, key, version: job?.version })
    refresh()
    notice(t("已提交服务申请", "Request submitted"))
    close()
    go(path + "/" + r.id + (job ? "?job=" + job.id : ""))
  })
  return (
    <Modal title={t("申请服务", "Request service")} locked={send.busy} close={close}>
      <form onSubmit={send.run}>
        <div className="modal-body stack">
          <strong>
            {grant.customer} {job && "· " + job.number}
          </strong>
          <label>
            {t("申请类型", "Type")}
            <select name="kind" value={kind} onChange={(e) => choose(e.target.value)}>
              {Object.keys(kinds)
                .filter((k) => k !== "extra" || (job && grant.permissions.includes("extras")))
                .map((k) => (
                  <option value={k} key={k}>
                    {nameOf(t, kinds, k)}
                  </option>
                ))}
            </select>
          </label>
          {kind === "extra" && (
            <Flag>
              {t(
                "先提交服务要求，货代核价后由你决定是否接受。",
                "Send the request first. You can decide once the forwarder sends an offer.",
              )}
            </Flag>
          )}
          <label>
            {t("客户请求编号", "Your reference")}
            <input name="reference" maxLength={120} required />
          </label>
          <label>
            {t("主题", "Subject")}
            <input name="subject" maxLength={130} required />
          </label>
          <label>
            {t("具体要求", "Description")}
            <textarea name="request" maxLength={1400} rows={5} required />
          </label>
          <label>
            {t("希望处理日期", "Requested by")}
            <input name="due_on" type="date" min={day()} defaultValue={day(1)} required />
          </label>
        </div>
        <FormFooter
          submit={t("提交申请", "Submit request")}
          close={close}
          busy={send.busy}
          error={send.error}
        />
      </form>
    </Modal>
  )
}

export function Services() {
  const { t } = useLang(),
    { grant } = usePortal(),
    { query, params, select } = useFilters()
  const [open, set] = useState(false)
  const target = params.get("job")
  const j = useClientData<Job>(target ? "jobs/" + target : null)
  const { data, error, retry } = useClientData<Listing<Row>>("services" + query)
  const create = target
    ? j.data && !["closed", "cancelled"].includes(j.data.stage)
    : grant.scope === "account"
  if (target && !j.data) return <Load error={j.error} retry={j.retry} />
  return (
    <section className="portal-page">
      <PageTitle
        title={t("服务申请", "Service requests")}
        context={j.data?.number}
        actions={
          <>
            {!target && grant.permissions.includes("track") && (
              <Link className="btn" to="/client/jobs">
                <ClipboardList size={16} />
                {t("按单票申请", "Choose a shipment")}
              </Link>
            )}
            {create && (
              <button className="btn primary" onClick={() => set(true)}>
                <Plus size={16} />
                {target ? t("申请服务", "Request service") : t("一般咨询", "General request")}
              </button>
            )}
          </>
        }
      />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField
            label={t("工单、单票、参考号或主题", "Request, shipment, reference or subject")}
          />
          <Filter
            name="kind"
            label={t("全部类型", "All types")}
            choices={Object.fromEntries(
              Object.entries(kinds).filter(
                ([k]) => k !== "extra" || grant.permissions.includes("extras"),
              ),
            )}
          />
          {target && (
            <button className="link" onClick={() => select("job", "")}>
              {t("仅本票 · 显示全部", "One shipment · View all")}
            </button>
          )}
        </div>
        <Views views={views} counts={data?.counts} />
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {!data.results.length && (
              <Empty action={<Reset />}>{t("暂无匹配的服务记录。", "No matching requests.")}</Empty>
            )}
            {data.results.map((r) => (
              <Link className="cm-entry" key={r.id} to={path + "/" + r.id + query}>
                <MessagesSquare size={18} />
                <div>
                  <b>{r.subject}</b>
                  <small>
                    {[nameOf(t, kinds, r.kind), r.shipment?.number, r.number, r.reference]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                </div>
                <div>
                  <span className="cm-result" data-wait={r.action}>
                    {nameOf(t, states, r.state)}
                  </span>
                </div>
                <ChevronRight size={16} />
              </Link>
            ))}
            <Pages data={data} />
          </>
        )}
      </div>
      {open && create && <Create job={j.data} close={() => set(false)} />}
    </section>
  )
}

const amount = (line: Price) => line.currency + " " + money(line.sell, line.currency)
function Estimate({ item: r, offer: v }: { item: Detail; offer: Offer }) {
  const { t } = useLang(),
    c = v.copy
  const options: Vocabulary = {
    accept: ["接受追加报价", "Accept offer"],
    change: ["要求调整", "Request changes"],
    decline: ["拒绝报价", "Decline offer"],
  }
  return (
    <article className="portal-sheet cs-price">
      <div className="portal-line">
        <div>
          <h2>
            {t("追加服务报价", "Service offer")} · V{c.revision}
          </h2>
          <small>
            {timestamp(v.published)} · {t("有效至", "Valid through")} {c.valid_until}
          </small>
        </div>
        <span className="cm-result" data-wait={v.active}>
          {nameOf(t, prices, v.status)}
        </span>
      </div>
      <div className="cs-text stack">
        <b>
          {c.customer} · {c.shipment}
        </b>
        <p>{c.scope}</p>
        {c.lines.length > 0 ? (
          <div className="cp-total">
            {c.lines.map((line, i) => (
              <div key={i}>
                <b>{line.item}</b>
                <span>{amount(line)}</span>
              </div>
            ))}
            {c.totals.map((line) => (
              <div className="cp-balance" key={line.currency}>
                <b>{t("合计", "Total")}</b>
                <strong>{amount(line)}</strong>
              </div>
            ))}
          </div>
        ) : (
          <Flag>
            {c.included
              ? t("原约定已包含，无追加计价。", "Already included. No additional charges.")
              : t("本次对客无额外收费。", "No additional amount due from you.")}
          </Flag>
        )}
        <small className="file-hash">SHA-256 · {v.digest}</small>
        {v.active && (
          <>
            {!v.available && (
              <Flag danger>
                {t(
                  "报价条件需重新核实，请联系货代调整。",
                  "These terms need review. Request a revision.",
                )}
              </Flag>
            )}
            <div className="actions">
              {Object.keys(options)
                .filter((k) => k !== "accept" || v.available)
                .map((k) => (
                  <Action
                    title={nameOf(t, options, k)}
                    key={k}
                    danger={k === "decline"}
                    style={k === "accept" ? "btn primary" : "btn"}
                    path={"services/" + r.id}
                    version={r.version}
                    values={{ action: "decide", decision: k, digest: v.digest, revision: c.revision }}
                    help={
                      <>
                        <b>
                          {r.number} · V{c.revision} · {c.totals.map(amount).join(" / ")}
                        </b>
                        <p>{c.scope}</p>
                      </>
                    }
                    label={t("采购凭据或回复说明", "Purchasing reference or reply")}
                  />
                ))}
            </div>
          </>
        )}
      </div>
    </article>
  )
}
function Responses({ item: r }: { item: Detail }) {
  const { t } = useLang(),
    base = { path: "services/" + r.id, version: r.version }
  if (!r.open) return null
  return (
    <div className="portal-line">
      <div className="actions">
        {r.state === "waiting" && (
          <Action
            {...base}
            title={t("回复补充", "Reply with details")}
            values={{ action: "reply" }}
            max={900}
            style="btn primary"
          />
        )}
        {r.state === "delivered" && (
          <>
            <Action
              {...base}
              title={t("确认验收", "Accept result")}
              values={{ action: "accept" }}
              max={900}
              style="btn primary"
              help={t(
                "请先核对本次办理结果。确认后货代将复核交付及约定费用。",
                "Check the latest result. Your forwarder will verify the receipt and agreed charges.",
              )}
            />
            <Action
              {...base}
              title={t("提出异议", "Dispute result")}
              values={{ action: "dispute" }}
              max={900}
              danger
            />
          </>
        )}
        {r.state !== "waiting" && (
          <Action {...base} title={t("留言", "Send message")} values={{ action: "message" }} max={900} />
        )}
        {["new", "waiting"].includes(r.state) && (
          <Action
            {...base}
            title={t("撤回申请", "Withdraw request")}
            values={{ action: "withdraw" }}
            danger
          />
        )}
      </div>
    </div>
  )
}

export function ServiceDetail() {
  const { id } = useParams(),
    { t } = useLang()
  const { data: r, error, retry } = useClientData<Detail>("services/" + id)
  if (!r) return <Load error={error} retry={retry} />
  const latest = r.messages.find(
    (v) => !v.client && v.kind === (r.state === "waiting" ? "ask" : "deliver"),
  )
  return (
    <section className="portal-page">
      <PageTitle title={r.number} back={[path, t("服务申请", "Service requests")]} />
      <article className="portal-sheet cs-case">
        <div className="portal-line">
          <div>
            <small>
              {nameOf(t, kinds, r.kind)} · {timestamp(r.created)} · {r.reference}
            </small>
            <h2>{r.subject}</h2>
          </div>
          <span className="cm-result" data-wait={r.action}>
            {nameOf(t, states, r.state)}
          </span>
        </div>
        <div className="cs-text">
          <p>{r.request}</p>
          <div className="cs-dates">
            {r.shipment && (
              <Link to={"/client/jobs/" + r.shipment.id} className="link">
                {r.shipment.number} ↗
              </Link>
            )}
            {r.open && (
              <small>
                {t("跟进日期", "Next review")} · {r.due}
              </small>
            )}
            {r.delivered && (
              <small>
                {t("实际交付", "Delivered")} · {timestamp(r.delivered)}
              </small>
            )}
            {r.resolved && (
              <small>
                {t("结束", "Closed")} · {timestamp(r.resolved)}
              </small>
            )}
          </div>
        </div>
        {latest && ["waiting", "delivered"].includes(r.state) && (
          <div className="cb-response">
            <b>{nameOf(t, events, latest.kind)}</b>
            <p>{latest.text}</p>
          </div>
        )}
        {r.state === "confirming" && (
          <div className="cb-response">
            {t("已验收，等待货代复核。", "Receipt submitted for final review.")}
          </div>
        )}
        {r.papers.map((v) => (
          <Link
            className="cm-entry"
            to={"/client/papers/" + v.id + (r.shipment ? "?job=" + r.shipment.id : "")}
            key={v.id}
          >
            <FileText size={17} />
            <div>
              <strong>
                {nameOf(t, paperKinds, v.kind)} · {v.number}
              </strong>
              <small>
                {t("交件期限", "Document due")} · {v.due}
                {v.revision ? " · V" + v.revision : ""}
              </small>
            </div>
            <div>
              <span className="cm-result" data-wait={["requested", "change"].includes(v.state)}>
                {nameOf(t, paperStates, v.state)}
              </span>
            </div>
            <ChevronRight size={17} />
          </Link>
        ))}
        {r.state === "file" && !r.papers.length && (
          <div className="cb-response">
            {t("请联系货代核实单证权限。", "Contact your forwarder to check document access.")}
          </div>
        )}
        <Responses item={r} />
      </article>
      {r.offers.map((v) => (
        <Estimate key={v.digest} item={r} offer={v} />
      ))}
      {!!r.messages.length && (
        <article className="portal-sheet cs-thread">
          <div className="portal-line">
            <h2>{t("沟通记录", "Correspondence")}</h2>
          </div>
          {r.messages.map((m) => (
            <div key={m.id} className="portal-line">
              <div>
                <small>
                  {m.client ? t("我方", "You") : t("货代", "Forwarder")} · {timestamp(m.at)}
                </small>
                <b>
                  {nameOf(t, events, m.decision || m.kind)} {m.revision && " · V" + m.revision}
                </b>
                <p>{m.text}</p>
              </div>
            </div>
          ))}
        </article>
      )}
    </section>
  )
}
