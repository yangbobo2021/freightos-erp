// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import { Upload, FileText, ChevronRight } from "lucide-react"
import { useLang } from "../api"
import { documents, timestamp } from "../labels"
import { nameOf, type Vocabulary } from "../movement"
import { Load, Empty, Modal, useSubmit, FormFooter } from "../ui"
import { useClientData, usePortal } from "./runtime"
import { PageTitle, Pages, SearchField, Reset, Views, useFilters, type Listing } from "./listing"
import { ClientFile } from "./actions"

const views: Vocabulary = {
  all: ["全部", "All"],
  action: ["待我交件", "To submit"],
  office: ["货代核收中", "With forwarder"],
  done: ["已结束", "Finished"],
}
export const paperStates: Vocabulary = {
  requested: ["待交件", "Requested"],
  change: ["待补正", "Correction needed"],
  received: ["货代核收中", "With forwarder"],
  accepted: ["已核收", "On file"],
  void: ["已终止", "Discontinued"],
}
const verdict: Vocabulary = { return: ["退回补正", "Please correct"], accept: ["已核收", "On file"] }
export const paperKinds: Vocabulary = {
  ...documents,
  hbl: ["分单", "House bill"],
  mbl: ["直单", "Direct bill"],
}
type Paper = {
  id: number
  version: number
  number: string
  kind: string
  state: string
  due: string
  shipment: number
  job: string
  reference: string
  revision: number
}
type Detail = Paper & {
  case: { id: number; number: string } | null
  message: string
  closure: string
  closed_at: string | null
  issues: {
    revision: number
    created_at: string
    filename: string
    size: number
    checksum: string
    note: string
    decision: string
    reply: string
    decided_at: string | null
  }[]
}

const outstanding = (p: Paper) => ["requested", "change"].includes(p.state)
type JobInfo = { id: number; version: number; number: string; direct: boolean; stage: string }
type Target = { job: JobInfo; record?: never } | { record: Paper; job?: never }

function UploadBox({ close, job, record }: Target & { close: () => void }) {
  const { api, notice, refresh } = usePortal(),
    { t } = useLang(),
    go = useNavigate()
  const { busy, error, run } = useSubmit(async (form, key) => {
    const f = form.get("file")
    if (!(f instanceof File) || f.size === 0 || f.size > 8 * 1024 * 1024)
      throw Error(t("请选择 8 MB 以内非空文件。", "Choose a non-empty file up to 8 MB."))
    if (job) form.set("shipment", String(job.id))
    const result = await api<{ id: number }>(record ? "client/papers/" + record.id : "client/papers", {
      data: form,
      key,
      version: (job || record).version,
    })
    close()
    refresh()
    notice(t("文件已提交，等待货代核收。", "Submitted for review by your forwarder."))
    if (job) go("/client/papers/" + result.id)
  })
  return (
    <Modal
      locked={busy}
      close={close}
      title={t("提交文件", "Submit file") + " · " + (job?.number || record?.job)}
    >
      <form onSubmit={run}>
        <div className="modal-body stack">
          {record ? (
            <b>
              {nameOf(t, paperKinds, record.kind)} · {record.number}
            </b>
          ) : (
            <label>
              {t("文件类型", "Document type")}
              <select name="kind" required defaultValue="">
                <option value="">{t("请选择", "Select")}</option>
                {Object.keys(paperKinds)
                  .filter((k) => job.direct || k !== "mbl")
                  .map((k) => (
                    <option key={k} value={k}>
                      {nameOf(t, paperKinds, k)}
                    </option>
                  ))}
              </select>
            </label>
          )}
          <label>
            {t("文件原件", "Original file")}
            <input name="file" type="file" accept=".pdf,.xlsx,.csv,.txt,.jpg,.jpeg,.png" required />
            <small>PDF · XLSX · CSV · TXT · JPEG · PNG · ≤ 8 MB</small>
          </label>
          <label>
            {t("说明（选填）", "Comments (optional)")}
            <textarea rows={3} name="note" maxLength={300} />
          </label>
          <small>
            {t(
              "请核实单票和文件内容。提交后由货代核收，补正时保留原版本。",
              "Verify shipment and contents before submitting. Previous versions remain on file.",
            )}
          </small>
        </div>
        <FormFooter busy={busy} close={close} error={error} submit={t("提交文件", "Submit file")} />
      </form>
    </Modal>
  )
}

export function SendFile(target: Target) {
  const { t } = useLang()
  const [open, show] = useState(false)
  return (
    <>
      <button className="btn primary" onClick={() => show(true)}>
        <Upload size={15} />
        {t("提交文件", "Submit file")}
      </button>
      {open && <UploadBox {...target} close={() => show(false)} />}
    </>
  )
}

export function Papers() {
  const { t } = useLang(),
    { params, query, select } = useFilters()
  const { data, error, retry } = useClientData<Listing<Paper>>("papers" + query)
  return (
    <section className="portal-page">
      <PageTitle
        title={t("提交与补件", "Submissions")}
        actions={
          <Link className="btn" to="/client/jobs">
            {t("选择单票交件", "Choose shipment to submit")}
          </Link>
        }
      />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField label={t("交接号、单票或参考号", "Request, shipment or reference")} />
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
              <Empty action={<Reset />}>{t("没有匹配的交接记录", "No matching submissions")}</Empty>
            )}
            {data.results.map((r) => (
              <Link key={r.id} to={"/client/papers/" + r.id + query} className="cm-entry">
                <FileText size={17} />
                <div>
                  <b>
                    {nameOf(t, paperKinds, r.kind)} · {r.job}
                  </b>
                  <small>
                    {r.number} · {r.reference} {outstanding(r) && " · " + t("期限", "Due") + " " + r.due}
                  </small>
                </div>
                <div>
                  <span className="cm-result" data-wait={outstanding(r)}>
                    {nameOf(t, paperStates, r.state)}
                  </span>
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

export function PaperDetail() {
  const { t } = useLang(),
    { id } = useParams()
  const { data: r, error, retry } = useClientData<Detail>("papers/" + id)
  if (!r) return <Load error={error} retry={retry} />
  return (
    <section className="portal-page">
      <PageTitle
        title={r.number}
        back={["/client/papers", t("提交与补件", "Submissions")]}
        actions={
          <>
            <Link className="btn" to={"/client/jobs/" + r.shipment}>
              {r.job}
            </Link>
            {outstanding(r) && <SendFile record={r} />}
          </>
        }
      />
      <section className="portal-sheet cm-body">
        <div className="portal-line">
          <div>
            <h2>
              {nameOf(t, paperKinds, r.kind)} · {r.job}
            </h2>
            <p>
              {r.reference} {outstanding(r) && t("交件期限", "Due") + " · " + r.due}
            </p>
          </div>
          <span className="cm-result" data-wait={outstanding(r)}>
            {nameOf(t, paperStates, r.state)}
          </span>
        </div>
        {r.case && (
          <div className="portal-line">
            <Link className="link" to={"/client/services/" + r.case.id + "?job=" + r.shipment}>
              {t("查看服务申请", "View service request")} · {r.case.number} ↗
            </Link>
          </div>
        )}
        {r.message && <div className="cm-text">{r.message}</div>}
        {r.closure && (
          <div className="portal-line">
            <p>
              {r.closed_at && timestamp(r.closed_at)} · {r.closure}
            </p>
          </div>
        )}
        {r.state === "accepted" && (
          <div className="portal-line">
            <p>
              {t(
                "货代已收件，单证复核及放行状态请另行确认。",
                "Your forwarder received the document. Check review and clearance separately.",
              )}
            </p>
          </div>
        )}
      </section>
      {r.issues.map((v) => (
        <article key={v.revision} className="portal-sheet cm-body">
          <div className="portal-line">
            <div>
              <b>
                V{v.revision} · {v.filename}
              </b>
              <p>
                {timestamp(v.created_at)} · {(v.size / 1024).toFixed(1)} KB
              </p>
              {v.note && <p>{v.note}</p>}
              <details>
                <summary>SHA-256</summary>
                <code>{v.checksum}</code>
              </details>
            </div>
            <ClientFile
              name={v.filename}
              path={"papers/" + id + "/files/" + v.revision}
              checksum={v.checksum}
            />
          </div>
          {v.decision && (
            <div className="portal-line">
              <div>
                <b>
                  {nameOf(t, verdict, v.decision)} · {v.decided_at && timestamp(v.decided_at)}
                </b>
                <p>{v.reply}</p>
              </div>
            </div>
          )}
        </article>
      ))}
    </section>
  )
}
