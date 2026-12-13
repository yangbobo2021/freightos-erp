// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useParams } from "react-router-dom"
import { Boxes, ChevronRight, Printer, ScanBarcode, Pencil } from "lucide-react"
import { timestamp } from "../labels"
import { useLang } from "../api"
import { nameOf, modeLabel, type Vocabulary } from "../movement"
import { Empty, Load, Flag } from "../ui"
import { usePortal, useClientData } from "./runtime"
import { PageTitle, SearchField, Views, Reset, Pages, useFilters, type Listing } from "./listing"
import { Action, ClientFile } from "./actions"
import { shipmentText, path, statuses, type Summary, type Pack, type Manifest } from "./packdata"
import { PackForm } from "./packform"
import { PackSummary } from "./packsummary"
import { PackageLabels } from "./packprint"
import "./packing.css"

const views: Vocabulary = {
  all: ["全部", "All"],
  action: ["待处理", "To do"],
  waiting: statuses.submitted,
  confirmed: statuses.accepted,
}

export function Packing() {
  const { t } = useLang(),
    { query } = useFilters()
  const { data, error, retry } = useClientData<Listing<Summary>>("packing" + query)
  return (
    <section className="portal-page">
      <PageTitle title={t("装箱与标签", "Packing & labels")} />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField
            label={t("按单票、箱单、运单号或参考号查找", "Shipment, packing list, waybill or reference")}
          />
        </div>
        <Views views={views} counts={data?.counts} />
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {!data.results.length && (
              <Empty action={<Reset />}>{t("暂无可办理的单票。", "No matching shipments.")}</Empty>
            )}
            {data.results.map((j) => (
              <Link className="cm-entry" key={j.id} to={path + "/" + j.id + query}>
                <Boxes size={18} />
                <div>
                  <b>
                    {j.number} · {j.origin} → {j.destination}
                  </b>
                  <small>{[modeLabel(t, j), j.reference, j.plan].filter(Boolean).join(" · ")}</small>
                </div>
                <div>
                  <span className="cm-result" data-wait={j.state === "change"}>
                    {j.state ? nameOf(t, statuses, j.state) : t("未提交", "Not submitted")}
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
function Past({ item: r, revision }: { item: Pack; revision: number }) {
  const { data, error, retry } = useClientData<{ manifest: Manifest; checksum: string }>(
    "packing/" + r.id + "/editions/" + revision,
  )
  if (!data) return <Load error={error} retry={retry} />
  return (
    <div>
      <PackSummary manifest={data.manifest} />
      <small className="file-hash">SHA-256 · {data.checksum}</small>
    </div>
  )
}

function List({ item: r }: { item: Pack }) {
  const { t } = useLang(),
    { grant } = usePortal()
  const [editing, edit] = useState(false),
    [labels, print] = useState(false),
    [open, see] = useState<number>()
  const j = r.shipment,
    ready = r.valid && !!r.current,
    record = r.history[0]
  if (labels && ready) return <PackageLabels item={r} close={() => print(false)} />
  return (
    <>
      <article className="portal-sheet cb-record noprint">
        <div className="portal-line">
          <div>
            <b>
              {modeLabel(t, j)} · {j.origin} → {j.destination} · {j.quantity} × {j.equipment}
            </b>
            <small>{shipmentText(t, j)}</small>
          </div>
          <Link className="link" to={"/client/jobs/" + r.id}>
            {j.number} ↗
          </Link>
        </div>
        {r.state === "accepted" && !r.valid && (
          <div className="portal-line">
            <Flag danger>
              {t(
                "运单或货物资料已经变更，请联系货代重新核对。",
                "Shipment or cargo data has changed. Please check with your forwarder.",
              )}
            </Flag>
          </div>
        )}
        {(r.closing || r.reopening || record?.answer) && (
          <div className="cb-response">{r.closing || r.reopening || record?.answer}</div>
        )}
        <div className="portal-line">
          <span className="cm-result" data-wait={r.state === "change"}>
            {r.state ? nameOf(t, statuses, r.state) : t("未提交", "Not submitted")}
          </span>
          {!editing && (
            <div className="actions">
              {r.editable && (
                <button className="btn primary" onClick={() => edit(true)}>
                  <Pencil size={15} />
                  {r.state === "change"
                    ? t("补正装箱单", "Correct list")
                    : r.draft.length
                      ? t("继续编辑", "Continue editing")
                      : t("编制装箱单", "Prepare packing list")}
                </button>
              )}
              {["submitted", "change"].includes(r.state) && (
                <Action
                  title={t("撤回箱单", "Withdraw list")}
                  path={"packing/" + r.id}
                  version={r.version}
                  values={{ action: "withdraw", load_version: r.load_version }}
                  label={t("撤回原因", "Reason")}
                  danger
                />
              )}
              {ready && (
                <>
                  <ClientFile
                    path={"packing/" + r.id + "/download/" + r.revision}
                    name={r.number + "-V" + r.revision + ".xlsx"}
                    title={t("下载箱单 · XLSX", "Download · XLSX")}
                  />
                  <button className="btn" onClick={() => window.print()}>
                    <Printer size={15} />
                    {t("打印装箱单", "Print packing list")}
                  </button>
                  {r.stage !== "draft" && (j.house || j.direct) && (
                    <button className="btn primary" onClick={() => print(true)}>
                      <ScanBarcode size={16} />
                      {t("包件标签", "Piece labels")}
                    </button>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      </article>
      {editing && r.editable ? (
        <PackForm item={r} close={() => edit(false)} />
      ) : (
        <>
          {!!r.draft.length && (
            <div className="portal-sheet pl-body noprint">
              <b>
                {t("未提交草稿", "Draft")} · {r.draft_reference} · {r.draft.length} {t("行", "lines")}
              </b>
            </div>
          )}
          {r.current && (
            <article className="portal-sheet pl-body">
              <div className="pl-heading">
                <small>
                  {grant.customer} · {r.number} V{r.revision} · {j.number}
                </small>
                <h2>
                  {ready
                    ? t("装箱单", "Packing list")
                    : t("已提交版本 · 未生效", "Submitted copy · not current")}
                </h2>
                <b>
                  {r.current.shipment.origin} → {r.current.shipment.destination} ·{" "}
                  {j.house || j.direct || j.reference}
                </b>
              </div>
              <PackSummary manifest={r.current} diff={r.differences} job={j} />
              <small className="file-hash">SHA-256 · {r.digest}</small>
            </article>
          )}
          {!!r.history.length && (
            <section className="portal-sheet pl-body noprint">
              <h3>{t("版本记录", "Version history")}</h3>
              {r.history.map((h) => (
                <div key={h.revision}>
                  <div className="portal-line">
                    <div>
                      <b>
                        V{h.revision} · {timestamp(h.created_at)} ·{" "}
                        {h.revoked_at
                          ? t("核收已撤回", "Revoked")
                          : nameOf(t, statuses, h.result || "submitted")}
                      </b>
                      <p>{h.answer}</p>
                      {h.revoked_note && <p>{h.revoked_note}</p>}
                    </div>
                    {h.revision < r.revision && (
                      <button
                        className="link"
                        onClick={() => see(open === h.revision ? undefined : h.revision)}
                      >
                        {open === h.revision ? t("收起", "Close") : t("查看此版", "View revision")}
                      </button>
                    )}
                  </div>
                  {open === h.revision && <Past item={r} revision={h.revision} />}
                </div>
              ))}
            </section>
          )}
        </>
      )}
    </>
  )
}

export function PackDetail() {
  const { id } = useParams(),
    { t } = useLang()
  const { data: r, error, retry } = useClientData<Pack>("packing/" + id)
  if (!r) return <Load error={error} retry={retry} />
  return (
    <section className="portal-page">
      <PageTitle
        title={r.number || r.shipment.number}
        back={[path, t("装箱与标签", "Packing & labels")]}
      />
      <List item={r} key={r.id + "-" + r.load_version + "-" + r.version} />
    </section>
  )
}
