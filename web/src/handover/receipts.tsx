// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { Download } from "lucide-react"
import { useApp, useLang, useQuery, saveBlob, queryString } from "../api"
import { ops, documents, stages, timestamp } from "../labels"
import { Modal, Load, Flag, FormFooter, useSubmit } from "../ui"
import { Card } from "../panels"
import type { Packet, Paper, Progress } from "./transfer"

type Pack = {
  id: number
  job: string
  number: string
  revision: number
  files: { name: string; size: number }[]
}
const size = (bytes: number) =>
  bytes > 1024 * 1024 ? (bytes / 1024 / 1024).toFixed(2) + " MB" : Math.ceil(bytes / 1024) + " KB"
export function PaperOptions({ link, source, kind }: { link: number; source: number; kind: string }) {
  const { t } = useLang()
  const { data, ...state } = useQuery<Pack[]>("transfers/papers?" + queryString({ link, source, kind }))
  return (
    <fieldset className="xl-choice">
      <legend>{t("可选电子交单批次", "Optional electronic packs")}</legend>
      {!data ? (
        <Load {...state} />
      ) : data.length ? (
        <>
          <p className="xl-caption">
            {t(
              "原件将完整送达，包括其中的价格、联系人及任何批注。仅勾选已获授权的批次。",
              "Originals include any prices, contacts and annotations. Select authorized packs only.",
            )}
          </p>
          {data.map((p) => (
            <label key={p.id} className="xl-file-option">
              <input type="checkbox" name="packs" value={p.id} />
              <span>
                {p.job} · {p.number} v{p.revision}
                <small>{p.files.map((f) => f.name + " · " + size(f.size)).join(" / ")}</small>
              </span>
            </label>
          ))}
        </>
      ) : (
        <p className="xl-caption">
          {t("没有向此代理交单的已复核电子清单。", "No reviewed electronic packs for this agent.")}
        </p>
      )}
    </fieldset>
  )
}

type Request = { label: string; url: string; summary: string; extra: Record<string, string | number> }
function Confirm({ x, action, close }: { x: Packet; action: Request; close: () => void }) {
  const { api, refresh, notice } = useApp()
  const { t } = useLang()
  const submit = useSubmit(async (form, key) => {
    await api("transfers/" + x.id + "/" + action.url, {
      data: { ...action.extra, evidence: form.get("evidence") },
      key,
      version: x.version,
    })
    refresh()
    notice(t("已登记", "Recorded"))
    close()
  })
  return (
    <Modal title={action.label} close={close} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <p>
            {x.number} · {action.summary}
          </p>
          <label>
            {t("核对依据 · 仅本机构", "Review evidence · private")}
            <textarea name="evidence" minLength={3} maxLength={500} required />
          </label>
        </div>
        <FormFooter
          {...submit}
          close={close}
          submit={action.label}
          danger={action.extra.result === "returned"}
        />
      </form>
    </Modal>
  )
}

export function Receipts({ x }: { x: Packet }) {
  const { t } = useLang()
  const { workspace, api, notice } = useApp()
  const [action, set] = useState<Request>()
  const [busy, wait] = useState(false)
  const out = x.direction === "out",
    authorized = ops.includes(workspace.role),
    active = x.active && x.current && ["sent", "accepted"].includes(x.state)
  async function download(f: Paper) {
    wait(true)
    try {
      const blob = await api<Blob>("transfers/" + x.id + "/files/" + f.slot, { download: true })
      saveBlob(blob, f.name)
    } catch (e) {
      notice((e as Error).message, true)
    } finally {
      wait(false)
    }
  }
  return (
    <Card title={t("电子交单与逐件回执", "Electronic packs and receipts")}>
      <div className="stack">
        <Flag>
          {out
            ? t(
                "交付原件全文。请逐件核对内容和对方权限，退回、撤回或更正后请检查原交单状态。",
                "Original files are delivered in full. Verify the recipient and check each pack after a return, recall or correction.",
              )
            : t(
                "下载不代表收妥。接收整票后可逐件入档或退补，入档文件仍须本地复核。",
                "Downloading is separate from acceptance. After receiving the jobs, file or return each document. Filed copies still need local review.",
              )}
        </Flag>
        <div className="xl-houses">
          {x.data.documents?.map((f) => {
            const reply = x.files?.find((r) => r.slot === f.slot)
            const type = documents[f.kind] ? t(...documents[f.kind]) : f.kind
            const summary = [f.job, type, f.name].join(" · ")
            const path = "files/" + f.slot
            const act = (label: string, result?: string) => (
              <button
                className={"btn " + (result === "returned" ? "negative" : "primary")}
                onClick={() =>
                  set({
                    label,
                    url: path + (result ? "/take" : "/post"),
                    extra: result ? { result } : {},
                    summary,
                  })
                }
              >
                {label}
              </button>
            )
            return (
              <article key={f.slot} className="xl-house">
                <div className="xl-route">
                  {f.job} ·{" "}
                  {reply?.pack ? (
                    <Link className="link" to={"/work/dossiers/" + reply.pack}>
                      {f.pack}
                    </Link>
                  ) : (
                    f.pack
                  )}{" "}
                  v{f.revision}
                </div>
                <b>
                  {type} · {f.name} · {size(f.size)}
                </b>
                <p className="xl-hash">{f.checksum}</p>
                {reply?.receipt && (
                  <p>
                    {reply.result === "accepted" ? t("已收妥", "Filed") : t("已退补", "Returned")} ·{" "}
                    {reply.receipt} ·{" "}
                    {reply.posted
                      ? t("回执已登记", "Receipt posted")
                      : reply.pending || !out
                        ? t("待发方核对", "Awaiting sender")
                        : t("原批次已处理或变更", "Original delivery resolved or revised")}
                  </p>
                )}
                <div className="actions">
                  {reply && !reply.available && !reply.receipt && (
                    <small>
                      {t("原交单已变更，请联系发件方", "Original delivery revised. Contact the sender.")}
                    </small>
                  )}
                  {authorized &&
                    reply?.available !== false &&
                    (active || (out && x.state === "draft" && x.active)) &&
                    reply?.result !== "returned" && (
                      <button className="btn" disabled={busy} onClick={() => download(f)}>
                        <Download size={15} />
                        {t("下载原件", "Download")}
                      </button>
                    )}
                  {reply?.document && (
                    <Link to={"/documents/" + reply.document} className="link">
                      {t("本地文件", "Filed copy")}
                    </Link>
                  )}
                  {authorized &&
                    !out &&
                    active &&
                    x.state === "accepted" &&
                    reply?.pending &&
                    !reply.result && (
                      <>
                        {act(t("接收入档", "File locally"), "accepted")}
                        {act(t("退补", "Return"), "returned")}
                      </>
                    )}
                  {authorized &&
                    out &&
                    reply?.receipt &&
                    reply.pending &&
                    !reply.posted &&
                    act(t("登记逐件回执", "Post receipt"))}
                </div>
              </article>
            )
          })}
        </div>
      </div>
      {action && <Confirm x={x} action={action} close={() => set(undefined)} />}
    </Card>
  )
}

export function Updates({ x, progress: p }: { x: Packet; progress: Progress }) {
  const { workspace } = useApp()
  const { t } = useLang()
  const [action, set] = useState<Request>()
  const [selected, choose] = useState("")
  const available = p.options.find((m) => m.id === Number(selected))
  const out = x.direction === "out"
  const can = ops.includes(workspace.role)
  return (
    <Card title={t("目的地节点回传", "Destination progress")}>
      <div className="stack">
        <p className="xl-caption">
          {t(
            "只回传原票号、实际节点、业务日期和时区。核对不会改变发件方的单票进度。",
            "Only the source job, milestone, date and time zone are shared. Acknowledging a milestone leaves sender progress unchanged.",
          )}
        </p>
        {!out &&
          can &&
          x.current &&
          x.active &&
          (p.options.length ? (
            <div className="xl-publish">
              <select
                aria-label={t("待回传节点", "Available milestone")}
                value={selected}
                onChange={(e) => choose(e.target.value)}
              >
                <option value="">{t("选择已登记的实际节点", "Select a recorded milestone")}</option>
                {p.options.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.job} → {m.source} · {t(...stages[m.stage])} · {m.day}
                  </option>
                ))}
              </select>
              <button
                className="btn primary"
                disabled={!available}
                onClick={() =>
                  available &&
                  set({
                    label: t("回传节点", "Send milestone"),
                    summary: [
                      available.source,
                      t(...stages[available.stage]),
                      available.day,
                      workspace.time_zone,
                    ].join(" · "),
                    url: "progress/send",
                    extra: { milestone: available.id },
                  })
                }
              >
                {t("回传节点", "Send milestone")}
              </button>
            </div>
          ) : (
            <p>{t("暂无可回传的新节点", "No new milestones to share")}</p>
          ))}
        <div className="xl-houses">
          {p.events.map((e) => (
            <article className="xl-house" key={e.notice}>
              <div className="xl-route">
                {e.notice} · {e.source}
              </div>
              <b>
                {t(...stages[e.stage])} · {e.day} · {e.zone}
              </b>
              <p>
                {t("回传", "Reported")} · {timestamp(e.sent)}
              </p>
              {e.checked ? (
                <p>
                  {t("已核对", "Checked")} · {timestamp(e.checked)}
                </p>
              ) : out && can ? (
                <button
                  className="btn"
                  onClick={() =>
                    set({
                      label: t("核对回传", "Acknowledge"),
                      summary: [e.source, t(...stages[e.stage]), e.day, e.zone].join(" · "),
                      url: "progress/check",
                      extra: { notice: e.notice },
                    })
                  }
                >
                  {t("核对回传", "Acknowledge")}
                </button>
              ) : (
                <p>{t("待核对", "Pending review")}</p>
              )}
            </article>
          ))}
        </div>
      </div>
      {action && <Confirm x={x} action={action} close={() => set(undefined)} />}
    </Card>
  )
}
