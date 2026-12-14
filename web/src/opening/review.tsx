// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Check, Undo2, RefreshCw, FileClock } from "lucide-react"
import { useQuery, useLang, useApp } from "../api"
import { day, timestamp, money, type T } from "../labels"
import {
  Heading,
  Load,
  Flag,
  FormFooter,
  Modal,
  useSubmit,
  Status,
  DownloadButton,
  DetailList,
} from "../ui"
import { Totals, Control } from "./totals"
import { Lines } from "./manifest"
import {
  type Batch,
  type Balance,
  type Intent,
  type Mark,
  type Kind,
  type Adjustment,
  resource,
  href,
  actionTitle,
  pageTitle,
  states,
  lineTag,
} from "./model"

function title(intent: Intent, t: T) {
  if (intent.revision && intent.action === "approve") return t("批准转回", "Approve return")
  return actionTitle(t)[intent.action]
}
function effect(b: Batch, i: Intent, t: T) {
  if (i.action === "request-return")
    return t(
      "提交后暂缓此项核销，另一位财务人员批准后才转回原币余额。",
      "Settlement pauses until a second finance reviewer decides on this return.",
    )
  if (i.action !== "approve")
    return i.revision
      ? t("解除此笔费用的转回暂缓，保留原余额。", "Resume settlement and keep the balance.")
      : t(
          "释放这一批次占用的编号并保留原件和复核记录。",
          "Release the reserved references and retain the file and decision.",
        )
  if (i.revision)
    return t(
      "作废此笔期初费用并按申请日期转回其全额，保留账务记录。",
      "Void this opening charge and reverse its full balance on the requested date. The register retains both entries.",
    )
  return b.kind === "balances"
    ? t(
        "批准后按交接日登记未结余额，进入收付与账龄，不增加本期营业额或成本。",
        "Post open amounts as of cutover for settlement and aging. Current revenue and costs will not change.",
      )
    : t(
        "批准后生成在办单票、关联主单和待办，保留原始进度。请先核对各行及在途凭据。",
        "Create shipments, link masters and assign follow-ups at the reported stages. Verify all rows and milestone evidence first.",
      )
}

function Decide({
  selected,
  close,
  reload,
}: {
  selected: { batch: Batch; intent: Intent }
  close: () => void
  reload: () => void
}) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp()
  const { batch: b, intent: i } = selected
  const { action, revision: adj, line: r } = i
  const request = action === "request-return"
  const label = title(i, t)
  const { busy, run, error } = useSubmit(async (form, key) => {
    const path =
      resource(b.kind) + "/" + b.id + "/" + (request ? action : adj ? "decide-return" : "decide")
    const data = request
      ? {
          line: i.fee!.line,
          charge_version: i.fee!.charge_version,
          effective_on: form.get("effective_on"),
          reason: form.get("reason"),
        }
      : { action, digest: adj?.digest || b.digest, adjustment: adj?.id, comment: form.get("comment") }
    await api(path, { data, version: b.version, key })
    close()
    refresh()
    notice(request ? t("已提交转回申请", "Return submitted") : t("已记录处理结果", "Decision recorded"))
  })
  return (
    <Modal title={label + " · " + (adj || b).number} close={close} locked={busy}>
      <form onSubmit={run}>
        <div className="modal-body stack ob-confirm">
          <div>
            <h3>
              {b.system} · {b.cutoff}
            </h3>
            {r ? (
              <>
                <p>
                  {lineTag(r.row, t)} · {r.party} · {r.invoice}
                </p>
                <b>
                  {r.currency} {money(r.balance, r.currency)}
                </b>
              </>
            ) : (
              <p>
                {b.source_name} · {b.preparer} · {b.summary.count}{" "}
                {b.kind === "balances" ? t("张", "bills") : t("票", "shipments")}
              </p>
            )}
            {adj && (
              <p>
                {adj.preparer} · {adj.effective_on} · {adj.reason}
              </p>
            )}
          </div>
          <Flag danger={request || (!!adj && action === "approve")}>{effect(b, i, t)}</Flag>
          {request && (
            <label>
              {t("转回日期", "Return date")}
              <input
                required
                name="effective_on"
                type="date"
                min={b.cutoff}
                max={day()}
                defaultValue={day()}
              />
            </label>
          )}
          <label>
            {request
              ? t("转回原因及依据", "Reason and evidence")
              : action === "withdraw"
                ? t("撤回原因", "Reason for withdrawal")
                : t("复核意见", "Review notes")}
            <textarea rows={3} name={request ? "reason" : "comment"} maxLength={400} required />
          </label>
          {error && (
            <button
              type="button"
              className="link"
              onClick={() => {
                close()
                reload()
              }}
            >
              {t("返回并刷新记录", "Close and refresh record")}
            </button>
          )}
        </div>
        <FormFooter
          submit={
            request
              ? t("提交申请", "Submit request")
              : action === "approve"
                ? t("确认批准", "Confirm approval")
                : label
          }
          busy={busy}
          close={close}
          error={error}
          danger={request || (!!adj && action === "approve")}
        />
      </form>
    </Modal>
  )
}
type Start = (i: Intent) => void
function Actions({
  mark,
  start,
  revision,
  line,
}: {
  mark: Mark
  start: Start
  revision?: Adjustment
  line?: Balance
}) {
  const { t } = useLang()
  const seed = { revision, line }
  if (mark.can_withdraw)
    return (
      <button type="button" className="btn" onClick={() => start({ ...seed, action: "withdraw" })}>
        <Undo2 size={16} />
        {t("撤回", "Withdraw")}
      </button>
    )
  if (!mark.can_decide) return null
  return (
    <>
      <button type="button" className="btn" onClick={() => start({ ...seed, action: "reject" })}>
        {t("退回", "Send back")}
      </button>
      <button
        type="button"
        className="btn primary"
        onClick={() => start({ ...seed, action: "approve" })}
      >
        <Check size={16} />
        {title({ ...seed, action: "approve" }, t)}
      </button>
    </>
  )
}
function Returns({ batch: b, start }: { batch: Batch; start: Start }) {
  const { t } = useLang()
  if (!b.adjustments?.length) return null
  const rows = new Map(b.rows.map((r) => [r.row, r]))
  return (
    <section className="card ob-requests">
      <div className="card-header">
        <h2>{t("期初转回", "Balance returns")}</h2>
      </div>
      {b.adjustments.map((a) => {
        const item = rows.get(a.row)
        const r = item && "invoice" in item ? item : undefined
        return (
          <div className="ob-extra" key={a.id}>
            <div>
              <h3>
                {a.number} <Status value={a.state} text={states(t)[a.state]} />
              </h3>
              <p>
                {lineTag(a.row, t)} · {r?.invoice} · {r?.party} ·{" "}
                <b>
                  {r?.currency} {r && money(r.balance, r.currency)}
                </b>
              </p>
              <p>
                {t("转回日期", "Return date")} {a.effective_on} · {a.reason}
              </p>
              <small>
                {a.preparer} · {timestamp(a.created_at)}
              </small>
              {a.decided_at && (
                <p>
                  {a.reviewer} · {timestamp(a.decided_at)} · {a.comment}
                </p>
              )}
            </div>
            {r && (
              <div className="actions">
                <Actions mark={a} revision={a} line={r} start={start} />
              </div>
            )}
          </div>
        )
      })}
    </section>
  )
}

export function Review({ kind, id }: { kind: Kind; id: string }) {
  const { t } = useLang()
  const path = resource(kind) + "/" + id
  const { data: b, error, retry } = useQuery<Batch>(path)
  const [selected, choose] = useState<{ intent: Intent; batch: Batch }>()
  if (!b) return <Load error={error} retry={retry} />
  const start: Start = (intent) => choose({ intent, batch: b })
  return (
    <div className="stack ob">
      <Heading
        title={
          <>
            {b.number} <Status value={b.state} text={states(t)[b.state]} />
          </>
        }
        subtitle={pageTitle(kind, t) + " · " + b.system + " · " + b.cutoff}
        back={href(kind)}
        actions={
          <>
            <button type="button" className="btn" onClick={retry}>
              <RefreshCw size={15} />
              {t("刷新", "Refresh")}
            </button>
            <Actions mark={b} start={start} />
          </>
        }
      />
      <section className="card ob-meta">
        <div className="card-header">
          <h2>
            <FileClock size={17} />
            {t("交接依据", "Cutover evidence")}
          </h2>
          <DownloadButton
            path={path + "/source"}
            name={b.source_name}
            label={t("下载原件", "Download original")}
          />
        </div>
        <div className="card-body">
          <DetailList
            items={[
              [t("原文件", "Original file"), b.source_name],
              [t("经办人", "Prepared by"), b.preparer + " · " + timestamp(b.created_at)],
              [t("核对依据", "Evidence"), b.evidence],
              [
                b.decided_at ? t("处理人", "Decided by") : t("复核要求", "Review required"),
                b.decided_at
                  ? b.reviewer + " · " + timestamp(b.decided_at)
                  : kind === "balances"
                    ? t("另一位财务人员", "Another finance reviewer")
                    : t("另一位主管", "Another manager"),
              ],
            ]}
          />
          {b.comment && <p>{b.comment}</p>}
          <div className="ob-digest">
            <span>SHA-256</span>
            <code>{b.checksum}</code>
          </div>
        </div>
      </section>
      <Returns batch={b} start={start} />
      <Totals summary={b.summary} />
      <Control summary={b.summary} data={b.controls} />
      <Lines source={b} start={start} />
      {b.can_decide && (
        <div className="ob-submit">
          <p>{t("核对完成后，请记录复核意见。", "Record your decision after verifying the source.")}</p>
          <div className="actions">
            <Actions mark={b} start={start} />
          </div>
        </div>
      )}
      {selected && <Decide selected={selected} close={() => choose(undefined)} reload={retry} />}
    </div>
  )
}
