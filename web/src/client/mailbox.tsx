// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useParams } from "react-router-dom"
import { ArrowRight, Mail, Paperclip, ChevronRight } from "lucide-react"
import { useLang } from "../api"
import { timestamp } from "../labels"
import { type Vocabulary, nameOf } from "../movement"
import { Load, Empty, Flag } from "../ui"
import { useClientData } from "./runtime"
import { PageTitle, Pages, SearchField, Views, Reset, type Listing, useFilters } from "./listing"
import { ClientFile, Action } from "./actions"
import "./mailbox.css"

type Notice = {
  id: number
  version: number
  number: string
  revision: number
  shipment: number
  job: string
  reference: string
  subject: string
  sent: string
  outcome: string
  required: boolean
  due: string
  files: number
  pending: boolean
}
type Detail = Notice & {
  text: string
  reply_at: string | null
  digest: string
  pack_version: number | null
  attachments: {
    index: number
    name: string
    size: number
    checksum: string
    result: string
    at: string | null
  }[]
}

const views: Vocabulary = {
  all: ["全部", "All"],
  reply: ["待回复", "Reply requested"],
  files: ["待核附件", "Review files"],
  answered: ["已回复", "Answered"],
}
const status: Vocabulary = {
  confirm: ["已收妥", "Acknowledged"],
  amend: ["已要求更正", "Correction requested"],
  bounce: ["未送达", "Undelivered"],
  sent: ["待核对", "Pending"],
  accepted: ["已收妥", "Accepted"],
  returned: ["已退回", "Returned"],
}

function Result({ v }: { v: Notice }) {
  const { t } = useLang()
  return (
    <span className="cm-result" data-wait={!v.outcome && v.required}>
      {v.outcome
        ? nameOf(t, status, v.outcome)
        : v.required
          ? t("待回复", "Reply requested")
          : t("已送达门户", "Delivered to portal")}
    </span>
  )
}

export function Notices() {
  const { t } = useLang(),
    { query, params, select } = useFilters()
  const { data, error, retry } = useClientData<Listing<Notice>>("notices" + query)
  return (
    <section className="portal-page">
      <PageTitle title={t("通知与交单", "Notices & files")} />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField
            label={t("查找通知、单号或客户参考", "Search notices, shipments and references")}
          />
          {params.has("job") && (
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
            {data.results.length === 0 && (
              <Empty action={<Reset />}>{t("没有匹配的通知", "No matching notices")}</Empty>
            )}
            {data.results.map((v) => (
              <Link key={v.id} to={"/client/notices/" + v.id + query} className="cm-entry">
                <Mail size={19} />
                <div>
                  <b>{v.subject}</b>
                  <small>
                    {timestamp(v.sent)} · {v.job} {v.reference} · V{v.revision}
                  </small>
                </div>
                <div>
                  {v.files > 0 && (
                    <span className="cm-files">
                      <Paperclip size={14} />
                      {v.files} {v.pending && t("待核附件", "Review files")}
                    </span>
                  )}
                  <Result v={v} />
                </div>
                <ChevronRight size={16} />
              </Link>
            ))}
            <Pages data={data} />
          </>
        )}
      </div>
    </section>
  )
}
export function NoticeDetail() {
  const { t } = useLang(),
    { id } = useParams(),
    path = "notices/" + id
  const { data: v, error, retry } = useClientData<Detail>(path)
  if (!v) return <Load error={error} retry={retry} />
  const ref = [v.job, v.reference, v.number, "V" + v.revision].filter(Boolean).join(" · ")
  const actions = { version: v.version, path }
  const approval = t(
    "确认收到本版通知。附件需逐份核对。",
    "Acknowledge this notice. Check each attachment separately.",
  )
  return (
    <section className="portal-page">
      <PageTitle
        title={v.number + " · V" + v.revision}
        back={["/client/notices", t("通知与交单", "Notices & files")]}
        actions={
          <Link className="btn" to={"/client/jobs/" + v.shipment}>
            {v.job}
            <ArrowRight size={14} />
          </Link>
        }
      />
      <article className="portal-sheet cm-body">
        <div className="portal-line">
          <div>
            <h2>{v.subject}</h2>
            <p>
              {timestamp(v.sent)} · {v.reference || v.job}
            </p>
          </div>
          <Result v={v} />
        </div>
        <div className="cm-text">{v.text}</div>
        <details>
          <summary>{t("版本校验值", "Edition digest")}</summary>
          <code>SHA-256 · {v.digest}</code>
        </details>
        <div className="portal-line">
          {v.outcome ? (
            <p>
              {v.reply_at && timestamp(v.reply_at)} · {nameOf(t, status, v.outcome)}
            </p>
          ) : (
            <>
              <p>
                {v.required
                  ? t("请于 " + v.due + " 前回复", "Please reply by " + v.due)
                  : t("按需回复", "Reply optional")}
              </p>
              <div className="actions">
                <Action
                  title={t("要求更正", "Request correction")}
                  {...actions}
                  values={{ action: "amend" }}
                  help={ref}
                />
                <Action
                  style="btn primary"
                  title={t("确认收到通知", "Acknowledge notice")}
                  {...actions}
                  values={{ action: "confirm" }}
                  help={
                    <>
                      {ref}
                      <br />
                      {approval}
                    </>
                  }
                />
              </div>
            </>
          )}
        </div>
      </article>
      {v.files > 0 && (
        <section className="portal-sheet cm-body">
          <div className="portal-line">
            <div>
              <h2>
                <Paperclip size={17} /> {t("交接文件", "Documents")} · {v.files}
              </h2>
              <p>
                {t(
                  "请逐份核对文件并填写回执。下载不会自动确认收妥。",
                  "Check each file and record a receipt. Downloading does not mark it accepted.",
                )}
              </p>
            </div>
          </div>
          {!v.attachments.length && (
            <div className="portal-line">
              <Flag>
                {t(
                  "此批文件已暂停取阅，请向货代确认最新版本。",
                  "Files unavailable. Check the current issue with your forwarder.",
                )}
              </Flag>
            </div>
          )}
          {v.attachments.map((f) => {
            const values = { index: f.index, pack_version: v.pack_version }
            return (
              <div className="portal-line" key={f.index}>
                <div>
                  <b>{f.name}</b>
                  <p>
                    {(f.size / 1024).toFixed(1)} KB · {nameOf(t, status, f.result)}{" "}
                    {f.at && timestamp(f.at)}
                  </p>
                  <details>
                    <summary>SHA-256</summary>
                    <code>{f.checksum}</code>
                  </details>
                </div>
                <div className="actions">
                  <ClientFile path={path + "/files/" + f.index} name={f.name} checksum={f.checksum} />
                  {f.result === "sent" && (
                    <>
                      <Action
                        {...actions}
                        help={f.name}
                        title={t("退回文件", "Return file")}
                        danger
                        values={{ ...values, action: "returned" }}
                        label={t("需补正内容", "What needs correction")}
                      />
                      <Action
                        {...actions}
                        help={f.name}
                        style="btn primary"
                        title={t("文件收妥", "Accept file")}
                        values={{ ...values, action: "accepted" }}
                        label={t("签收说明", "Receipt details")}
                      />
                    </>
                  )}
                </div>
              </div>
            )
          })}
        </section>
      )}
    </section>
  )
}
