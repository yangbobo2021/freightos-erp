// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { ArrowLeft, ChevronRight, Download, ExternalLink, FileCheck2, History } from "lucide-react"
import { saveBlob, useApp, useLang, useQuery } from "../api"
import { fields, labels } from "../labels"
import { useDisplay } from "./statement"
import { Load, Flag } from "../ui"
import {
  identify,
  pagePath,
  type Pointer,
  type Observation,
  type Facts,
  type Delta,
  type Summary,
  type Statement,
  type Pair,
} from "./types"
import type { Kind } from "../types"

const more: Record<string, Pair> = {
  shipments: ["单票", "Shipments"],
  rfqs: ["客户询价", "Enquiry"],
  details: ["关联版本与明细", "Related versions and details"],
  enquiry: ["客户询价", "Customer enquiry"],
  received_by: ["登记人", "Logged by"],
  responded_at: ["答复时间", "Response time"],
  response: ["回复客户", "Reply"],
  "rfq-files": ["询价跟进", "Enquiry tracking"],
  "rfq-bids": ["供应商回价", "Supplier offer"],
  "rfq-events": ["询价记录", "Enquiry activity"],
  "rfq-documents": ["回价凭据", "Bid evidence"],
  "rfq-selections": ["采购依据", "Sourcing decision"],
  "rfq-policies": ["询价规则", "Enquiry rules"],
  contacted_at: ["首次对客联络", "First contact"],
  waiting_edition: ["追问来件版本", "Source version awaiting reply"],
  next_at: ["下次跟进", "Next follow-up"],
  next_step: ["下一步", "Next action"],
  price_due: ["报价承诺", "Quote target"],
  reply_due: ["首响时限", "Reply target"],
  initial_due: ["初始目标", "Original target"],
  withdrawn: ["撤回依据", "Withdrawal reason"],
  request_proof: ["询价凭据", "Request evidence"],
  response_proof: ["答复凭据", "Response evidence"],
  requester: ["询价人", "Requester"],
  supplier: ["供应商", "Supplier"],
  tasks: ["任务", "Tasks"],
  quotes: ["报价", "Quotes"],
  charges: ["费用", "Charges"],
  bills: ["账单", "Bills"],
  payments: ["核销", "Allocations"],
  remittances: ["收付款", "Payments"],
  "air-files": ["空运主单", "Air files"],
  "air-bookings": ["空运订舱", "Air bookings"],
  "ocean-bookings": ["海运订舱", "Ocean bookings"],
  "bill-lines": ["账单行", "Bill lines"],
  attachments: ["附件", "Attachments"],
  replies: ["客户回复", "Customer replies"],
  briefs: ["办理方案", "Plans"],
  assessments: ["决策复核", "Decision reviews"],
  "air-advice": ["空运预报", "Air pre-alert"],
  "air-houses": ["空运分单", "House air waybill"],
  "air-loads": ["分单配载", "House load"],
  "air-packing": ["装机记录", "Packing record"],
  "air-sectors": ["航段履约", "Flight leg"],
  "air-incidents": ["空运异常", "Air incident"],
  "air-units": ["集装器", "Air unit"],
  flights: ["航班", "Flight"],
  "sea-parts": ["订舱分票", "Booking share"],
  "sea-requests": ["船司往来", "Carrier exchange"],
  "sea-units": ["海运箱", "Sea container"],
  "sea-events": ["箱动态", "Container movement"],
  "sea-claims": ["海运异常", "Ocean claim"],
  "gross-mass": ["核实总重", "Verified gross mass"],
  stuffing: ["装拆箱", "Stuffing and discharge"],
  voyages: ["航次动态", "Voyage events"],
  "ocean-advice": ["海运预报", "Ocean pre-alert"],
  "ocean-bills": ["海运提单", "Bills of lading"],
  "carrier-orders": ["承运委派", "Carrier orders"],
  "carrier-notices": ["承运来件", "Carrier messages"],
  "carrier-events": ["交接记录", "Handover"],
  "signed-receipts": ["签收回执", "Signed receipts"],
  funds: ["收付申请", "Funds request"],
  credits: ["账单调整", "Bill adjustment"],
  matches: ["对账依据", "Reconciliation"],
  payables: ["供应商账单", "Supplier invoices"],
  "supplier-mails": ["供应商邮件", "Supplier mail"],
  postings: ["入账记录", "Postings"],
  "job-effort": ["作业工时", "Time entries"],
  concepts: ["企业口径", "Business concept"],
  reversed_reason: ["冲销原因", "Reversal reason"],
  reference: ["参考号", "Reference"],
  charge: ["费用编号", "Charge"],
  remittance: ["收付款", "Remittance"],
  party: ["往来方", "Counterparty"],
  bill: ["账单", "Bill"],
  edition: ["版次", "Edition"],
  sequence: ["序号", "Sequence"],
  reserved: ["占用费用", "Charge reserved"],
  estimate: ["原估金额", "Estimated amount"],
  recorded: ["登记时间", "Recorded"],
  actor_name: ["经办人", "Operator"],
  fields: ["识别与核准字段", "Extracted and reviewed fields"],
  method: ["方式", "Method"],
  text: ["原文", "Original text"],
  filename: ["文件名", "File name"],
  mime: ["文件类型", "Content type"],
  source_name: ["原件名称", "Original name"],
  delta: ["入账变动", "Posting change"],
  tax_delta: ["税额变动", "Tax change"],
  payment: ["核销", "Allocation"],
  event: ["事件", "Event"],
  effective_on: ["生效日", "Effective date"],
  incident: ["异常", "Incident"],
  receipt: ["回执", "Receipt"],
  pieces: ["件数", "Pieces"],
  flight: ["航班", "Flight"],
  house: ["分单", "House"],
  plan: ["方案", "Plan"],
  vessel: ["船名", "Vessel"],
  voyage: ["航次", "Voyage"],
  verdict: ["复核结论", "Verdict"],
  worked_on: ["作业日", "Work date"],
  milestones: ["运输节点", "Milestones"],
  legs: ["运输段", "Legs"],
  cargo: ["货物", "Cargo"],
  version: ["版本", "Revision"],
  number: ["编号", "Number"],
  customer_name: ["客户", "Customer"],
  created_at: ["创建时间", "Created"],
  updated_at: ["更新时间", "Updated"],
  priority: ["优先级", "Priority"],
  item: ["费目", "Charge"],
  goal: ["目标", "Goal"],
  original: ["原始值", "Original"],
  state: ["状态", "Status"],
  id: ["记录", "Record"],
  shipment: ["单票", "Shipment"],
  resolution: ["完成说明", "Resolution"],
  stage: ["运输阶段", "Stage"],
  checksum: ["文件指纹", "File digest"],
  source_hash: ["原文指纹", "Source digest"],
  due_on: ["到期日", "Due date"],
  posted: ["已过账", "Posted"],
  target_at: ["目标时间", "Target time"],
  source: ["来源", "Source"],
  paid_on: ["资金日期", "Payment date"],
  owner: ["负责人", "Owner"],
  title: ["任务名称", "Title"],
  resolution_note: ["处理说明", "Resolution"],
  reviewed_by: ["复核人", "Reviewer"],
  approved_at: ["审批时间", "Reviewed at"],
  created_by: ["创建人", "Created by"],
  actor: ["操作人", "Actor"],
  change: ["变化", "Change"],
  due: ["到期日", "Due date"],
  decision: ["审批结论", "Decision"],
  reason: ["原因", "Reason"],
  note: ["说明", "Note"],
  evidence: ["业务凭据", "Evidence"],
  occurred_on: ["发生日期", "Event date"],
  kind: ["类型", "Type"],
  invoice: ["发票号", "Invoice"],
  issue_on: ["账单日期", "Date of issue"],
  when: ["时间", "When"],
  pass_through: ["代收代付", "Pass-through"],
}
export function term(name: string): Pair {
  return Object.hasOwn(more, name)
    ? more[name]
    : Object.hasOwn(fields, name)
      ? fields[name]
      : Object.hasOwn(labels, name)
        ? labels[name as Kind]
        : [name.replaceAll("_", " "), name.replaceAll("_", " ")]
}
export function value(raw: unknown) {
  if (raw == null || raw === "") return "—"
  if (typeof raw === "object") return JSON.stringify(raw, null, 2)
  return String(raw)
}
export function instant(at: string, zone: string, language: string) {
  return new Date(at).toLocaleString(language === "zh" ? "zh-CN" : "en-GB", {
    timeZone: zone,
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  })
}
export function DeltaRows({
  items,
  caption,
  kind,
  statement,
}: {
  items: Delta
  caption?: Pair
  kind?: string
  statement?: Statement
}) {
  const { t } = useLang()
  const describe = useDisplay()
  const rows = Object.entries(items).filter(
    ([, [before, after]]) => !(before == null && (after == null || after === "")),
  )
  if (!rows.length) return <small>{t("没有差异", "No differences")}</small>
  return (
    <div className="pf-deltas">
      <div className="pf-pair">
        <small>{caption?.[0] || t("变更前", "Before")}</small>
        <small>{caption?.[1] || t("变更后", "After")}</small>
      </div>
      {rows.map(([name, [a, b]]) => (
        <div key={name} className="pf-change">
          <b>{t(...term(name))}</b>
          <div className="pf-pair">
            <span>{describe(name, a, kind, statement) ?? value(a)}</span>
            <strong>
              {typeof b === "object" && b && "at_execution" in b
                ? t("执行时记录", "At execution")
                : (describe(name, b, kind, statement) ?? value(b))}
            </strong>
          </div>
        </div>
      ))}
    </div>
  )
}
export function Properties({ items }: { items: Facts }) {
  const { t } = useLang()
  return (
    <dl className="pf-values">
      {Object.entries(items).map(([k, v]) => (
        <div key={k}>
          <dt>{t(...term(k))}</dt>
          <dd>{value(v)}</dd>
        </div>
      ))}
    </dl>
  )
}
export function Compared({ record }: { record: Observation }) {
  const { t } = useLang()
  const changes: Delta = {}
  for (const [k, v] of Object.entries(record.current)) {
    if (JSON.stringify(v) !== JSON.stringify(record.then[k])) changes[k] = [record.then[k], v]
  }
  return (
    <div className="pf-snapshot">
      <strong>{identify(record.current, record)}</strong>
      <small>
        {" "}
        · v{record.version} {record.changed ? "→ v" + record.current.version : ""}
      </small>
      {record.changed ? (
        <>
          <p className="pf-warning">
            {t("业务记录已变更，请核对最新内容。", "The record changed. Review the current values.")}
          </p>
          <DeltaRows
            items={changes}
            kind={record.kind}
            caption={[t("引用时", "As cited"), t("当前", "Current")]}
          />
        </>
      ) : (
        <small>{t(" · 与当前一致", " · Still current")}</small>
      )}
      <details>
        <summary>{t("查看引用时的事实", "Facts when cited")}</summary>
        <Properties items={record.then} />
        {record.originals.map((o) => (
          <p key={o.uid}>
            {o.filename} · SHA-256 <code>{o.sha256}</code>
          </p>
        ))}
        {record.seal && <code>{record.seal}</code>}
      </details>
    </div>
  )
}
type Revision = {
  ordinal: number
  at: string
  role: string
  actor: string
  version: number
  verified: boolean
  operation: string
  seal: string
}
export type FileInfo = {
  uid: string
  version: number
  name: string
  sha256: string
  size: number
  mime: string
  disposed?: string
  held: boolean
  archived?: string
}
type Trail = {
  kind: string
  id: number
  current: Facts
  continuity: string
  more: boolean
  versions: Revision[]
  more_events: boolean
  selected?: Revision & {
    after: Facts
    changes: Delta
    changed_since: Delta
    origin: string
    reason?: string
  }
  events: {
    id: number
    at: string
    action: string
    actor?: string
    operation?: string
    changes?: Facts
  }[]
  originals: FileInfo[]
  related: { kind: string; records: { id: number; number?: string; version: number }[]; more: boolean }[]
  threads: Summary[]
}

export function Original({
  path,
  row,
  inventory = false,
}: {
  path?: string
  row: FileInfo
  inventory?: boolean
}) {
  const { api, workspace } = useApp()
  const { t } = useLang()
  const [url, setUrl] = useState("")
  const [excerpt, setExcerpt] = useState<string | null>(null)
  const [verified, verify] = useState(false)
  const limit = 64 * 1024
  const text =
    /^(?:text\/(?:csv|plain)|message\/rfc822)\b/i.test(row.mime) ||
    /\.(?:txt|csv|eml|edi|xml|json)$/i.test(row.name)
  const open = !!url || excerpt !== null
  const [busy, start] = useState(false)
  const [issue, error] = useState("")
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url)
    },
    [url],
  )
  async function get(preview = false) {
    if (!path) return
    start(true)
    verify(false)
    error("")
    try {
      const file = await api<Blob>(path + "/originals/" + row.uid, { download: true })
      const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer())
      const hash = [...new Uint8Array(digest)].map((n) => n.toString(16).padStart(2, "0")).join("")
      if (hash !== row.sha256)
        throw Error(t("原件指纹不一致，已停止打开。", "Digest mismatch. File not opened."))
      verify(true)
      if (!preview) saveBlob(file, row.name)
      else if (text) setExcerpt(await file.slice(0, limit).text())
      else setUrl(URL.createObjectURL(new Blob([file], { type: row.mime })))
    } catch (e) {
      error((e as Error).message)
    } finally {
      start(false)
    }
  }
  const image = ["image/png", "image/jpeg"].includes(row.mime)
  return (
    <div className="pf-file">
      <div>
        <FileCheck2 size={16} /> <strong>{row.name}</strong> · {row.size.toLocaleString()} B
      </div>
      <small>
        SHA-256 <code>{row.sha256}</code>
      </small>
      {row.held && <small>{t("已冻结", "On hold")}</small>}
      {row.archived && <small>{t("已归档", "Archived")}</small>}
      {!inventory && workspace.role === "admin" && (
        <Link className="link" to={"/settings/retention?item=" + row.uid}>
          {t("核对留存记录", "Review retention")}
        </Link>
      )}
      {row.disposed ? (
        <small>{t("按保留策略已处置", "Disposed under retention policy")}</small>
      ) : !path ? (
        <small>{t("当前无法读取业务来源", "Business source unavailable")}</small>
      ) : (
        <div className="actions">
          <button className="btn tiny" disabled={busy} onClick={() => get()}>
            <Download size={13} />
            {t("核验并下载", "Verify & download")}
          </button>
          {(image || row.mime === "application/pdf" || text) && (
            <button
              className="btn tiny"
              disabled={busy}
              onClick={() => {
                if (open) {
                  setUrl("")
                  setExcerpt(null)
                } else void get(true)
              }}
              aria-expanded={open}
            >
              {open ? t("收起原件", "Hide original") : t("查看原件", "View original")}
            </button>
          )}
        </div>
      )}
      {verified && (
        <small className="pf-digest">{t("原件指纹核验通过", "Original digest verified")}</small>
      )}
      {excerpt !== null && (
        <>
          <small>
            {t("原始文本", "Raw text")}
            {row.size > limit && t(" · 仅显示前 64 KiB", " · First 64 KiB only")}
          </small>
          <pre className="pf-file-text" tabIndex={0}>
            {excerpt}
          </pre>
        </>
      )}
      {url &&
        (image ? (
          <a href={url} target="_blank" rel="noreferrer">
            <img src={url} alt={row.name} />
          </a>
        ) : (
          <iframe title={row.name} src={url} />
        ))}
      {issue && <Flag danger>{issue}</Flag>}
    </div>
  )
}
export function Evidence({
  target,
  follow,
  resume,
}: {
  target: Pointer
  follow: (r: Pointer) => void
  resume: (uid: string) => void
}) {
  const { t, lang } = useLang(),
    { workspace } = useApp()
  const [at, pick] = useState("")
  const [compare, against] = useState("")
  const [page, browse] = useState(1)
  const [events, turn] = useState(1)
  const path = "evidence/" + target.kind + "/" + target.id
  const { data, error, retry } = useQuery<Trail>(
    path +
      "?page=" +
      page +
      "&events=" +
      events +
      (at ? "&at=" + at : "") +
      (compare ? "&compare=" + compare : ""),
  )
  if (!data) return <Load error={error} retry={retry} />
  const stamp = (r: Revision) =>
    "#" + r.ordinal + " · " + instant(r.at, workspace.time_zone, lang) + " · " + r.actor
  const link = pagePath(target),
    selected = data.selected
  return (
    <div className="pf-trail">
      <section>
        <small>
          {t(...term(data.kind))} · #{data.id} · {workspace.name}
        </small>
        <div className="section-header">
          <h3>{identify(data.current, target)}</h3>
          {link && (
            <Link className="link" to={link}>
              {t("原记录", "Record")} <ExternalLink size={13} />
            </Link>
          )}
        </div>
        {target.version && data.current.version !== target.version && (
          <Flag danger>
            {t(
              "记录已变更。下方显示最新资料，请重新核对。",
              "Record changed. Review the latest facts below.",
            )}
          </Flag>
        )}
        <details>
          <summary>{t("全部当前字段", "Current fields")}</summary>
          <Properties items={data.current} />
        </details>
      </section>
      {!!data.originals.length && (
        <section>
          <h4>
            {t("原始凭据", "Original files")} · {data.originals.length}
          </h4>
          {data.originals.map((row) => (
            <Original key={row.uid + "." + row.version} path={path} row={row} />
          ))}
        </section>
      )}
      <section>
        <h4>
          <History size={15} /> {t("版本对比", "Compare revisions")}
        </h4>
        {data.versions.length > 0 ? (
          <>
            <label>
              {t("读取版本", "Read revision")}
              <select value={at} onChange={(e) => pick(e.target.value)}>
                <option value="">{t("最新记录", "Latest")}</option>
                {data.versions.map((row) => (
                  <option value={row.ordinal} key={row.ordinal}>
                    {stamp(row)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("与哪个版本比较", "Compare with")}
              <select value={compare} onChange={(e) => against(e.target.value)}>
                <option value="">{t("变更前", "Before this change")}</option>
                {data.versions.map((row) => (
                  <option value={row.ordinal} key={row.ordinal}>
                    {stamp(row)}
                  </option>
                ))}
              </select>
            </label>
            {(page > 1 || data.more) && (
              <div className="actions">
                <button className="btn tiny" disabled={page === 1} onClick={() => browse(page - 1)}>
                  {t("较新", "Newer")}
                </button>
                <button className="btn tiny" disabled={!data.more} onClick={() => browse(page + 1)}>
                  {t("较早", "Older")}
                </button>
              </div>
            )}
          </>
        ) : (
          <small>{t("尚无可还原的版本", "No retained revision available")}</small>
        )}
        {selected && (
          <>
            <p>
              {stamp(selected)} · {selected.role}
            </p>
            <small>
              {selected.origin} ·{" "}
              {selected.verified ? t("校验通过", "Verified") : t("未通过", "Unverified")}
            </small>
            {data.continuity === "gap" && (
              <Flag danger>{t("相邻版本之间存在缺口。", "There is a gap between revisions.")}</Flag>
            )}
            {data.continuity === "baseline" && (
              <small>{t("已留存的最早基线", "Earliest retained baseline")}</small>
            )}
            {selected.reason && <p>{selected.reason}</p>}
            <DeltaRows items={selected.changes} />
            <details>
              <summary>{t("读取当时全部字段", "All fields at this revision")}</summary>
              <Properties items={selected.after || {}} />
              <small>
                {t("关联操作", "Operation")} <code>{selected.operation}</code>
              </small>
              <code>{selected.seal}</code>
            </details>
            {!!Object.keys(selected.changed_since).length && (
              <details>
                <summary>{t("与最新记录的差异", "Compare with current facts")}</summary>
                <DeltaRows items={selected.changed_since} />
              </details>
            )}
          </>
        )}
      </section>
      {!!data.threads.length && (
        <section>
          <h4>{t("关联对话", "Related conversations")}</h4>
          {data.threads.map((row) => (
            <button className="pf-row" key={row.uid} onClick={() => resume(row.uid)}>
              {row.title}
              <ChevronRight size={15} />
            </button>
          ))}
        </section>
      )}
      {!!data.related.length && (
        <section>
          <h4>{t("相关业务与附件", "Related records & attachments")}</h4>
          {data.related.map((group) => (
            <details key={group.kind} open={["documents", "attachments"].includes(group.kind)}>
              <summary>
                {t(...term(group.kind))} · {group.records.length}
                {group.more ? "+" : ""}
              </summary>
              {group.records.map((row) => (
                <button
                  className="pf-row"
                  key={row.id}
                  onClick={() => follow({ id: row.id, version: row.version, kind: group.kind })}
                >
                  {row.number || "#" + row.id} · v{row.version}
                  <ChevronRight size={15} />
                </button>
              ))}
            </details>
          ))}
        </section>
      )}
      <section>
        <h4>{t("操作记录", "Operations")}</h4>
        {data.events.map((e) => (
          <details key={e.id}>
            <summary>
              {e.action} · {e.actor} · {instant(e.at, workspace.time_zone, lang)}
            </summary>
            {e.changes && <Properties items={e.changes} />}
            {e.operation && <code>{e.operation}</code>}
          </details>
        ))}
        {(events > 1 || data.more_events) && (
          <div className="actions">
            <button className="btn tiny" disabled={events === 1} onClick={() => turn(events - 1)}>
              <ArrowLeft size={14} />
            </button>
            <button className="btn tiny" disabled={!data.more_events} onClick={() => turn(events + 1)}>
              {t("更早操作", "Older operations")}
            </button>
          </div>
        )}
      </section>
    </div>
  )
}
