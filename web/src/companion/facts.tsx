// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { ArrowLeft, ChevronRight, Download, ExternalLink, FileCheck2, History } from "lucide-react"
import { saveBlob, useApp, useLang, useQuery } from "../api"
import { fields, labels } from "../labels"
import { Load, Flag } from "../ui"
import {
  identify,
  pagePath,
  type Pointer,
  type Observation,
  type Facts,
  type Delta,
  type Summary,
  type Pair,
} from "./types"
import type { Kind } from "../types"

const more: Record<string, Pair> = {
  shipments: ["单票", "Shipments"],
  bills: ["账单", "Bills"],
  payments: ["核销", "Allocations"],
  remittances: ["收付款", "Payments"],
  "air-files": ["空运主单", "Air files"],
  "air-bookings": ["空运订舱", "Air bookings"],
  "ocean-bookings": ["海运订舱", "Ocean bookings"],
  "bill-lines": ["账单行", "Bill lines"],
  attachments: ["附件", "Attachments"],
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
export function DeltaRows({ items, caption }: { items: Delta; caption?: Pair }) {
  const { t } = useLang()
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
            <span>{value(a)}</span>
            <strong>
              {typeof b === "object" && b && "at_execution" in b
                ? t("执行时记录", "At execution")
                : value(b)}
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
          <DeltaRows items={changes} caption={[t("引用时", "As cited"), t("当前", "Current")]} />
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
type FileInfo = {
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

function Original({ path, row }: { path: string; row: FileInfo }) {
  const { api } = useApp()
  const { t } = useLang()
  const [url, setUrl] = useState("")
  const [busy, start] = useState(false)
  const [issue, error] = useState("")
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url)
    },
    [url],
  )
  async function get(preview = false) {
    start(true)
    error("")
    try {
      const file = await api<Blob>(path + "/originals/" + row.uid, { download: true })
      const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer())
      const hash = [...new Uint8Array(digest)].map((n) => n.toString(16).padStart(2, "0")).join("")
      if (hash !== row.sha256)
        throw Error(t("原件指纹不一致，已停止打开。", "Digest mismatch. File not opened."))
      if (preview) setUrl(URL.createObjectURL(new Blob([file], { type: row.mime })))
      else saveBlob(file, row.name)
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
      {row.disposed ? (
        <small>{t("按保留策略已处置", "Disposed under retention policy")}</small>
      ) : (
        <div className="actions">
          <button className="btn tiny" disabled={busy} onClick={() => get()}>
            <Download size={13} />
            {t("核验并下载", "Verify & download")}
          </button>
          {(image || row.mime === "application/pdf") && (
            <button className="btn tiny" disabled={busy} onClick={() => (url ? setUrl("") : get(true))}>
              {url ? t("收起原件", "Hide original") : t("查看原件", "View original")}
            </button>
          )}
        </div>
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
            <Original key={row.uid} path={path} row={row} />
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
