// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useNavigate } from "react-router-dom"
import { useApp, useLang } from "../api"
import { day, timestamp } from "../labels"
import { Modal, FormFooter, useSubmit, Flag } from "../ui"
import { dates, state, kind, type Action, type Application, type Report } from "./data"

export function RequestInfo({ row }: { row: Application }) {
  const { t } = useLang()
  return (
    <div className="jr-history">
      <div>
        <strong>
          {kind(row, t)} · {state(row, t)}
        </strong>
        <div>
          {row.applicant} · {timestamp(row.created_at)}
        </div>
        <p>{row.reason}</p>
        {row.acknowledged && row.inferred > 0 && (
          <small>{t("已确认推定日", "Inferred dates acknowledged")}</small>
        )}
        {row.target && (
          <Link className="link" to={"/periods/" + row.target}>
            {t("查看原锁账版本", "Original close")}
          </Link>
        )}
      </div>
      {row.reviewed_at && (
        <div>
          <strong>
            {row.state === "withdrawn" ? t("撤回记录", "Withdrawal") : t("复核记录", "Review")}
          </strong>
          <div>
            {row.reviewer} · {timestamp(row.reviewed_at)}
          </div>
          <p>{row.comment}</p>
        </div>
      )}
    </div>
  )
}

export function Decision({ action, data, close }: { action: Action; data: Report; close: () => void }) {
  const { t } = useLang(),
    { api, workspace, notice, refresh } = useApp()
  const navigate = useNavigate()
  const { summary: s, review: r } = data
  const request = action === "close" || action === "reopen"
  const unlock = action === "reopen" || (!request && r?.operation === "reopen")
  const title = {
    close: t("申请锁账", "Request close"),
    reopen: t("申请重开", "Request reopening"),
    approve: unlock ? t("批准重开", "Approve reopening") : t("批准锁账", "Approve close"),
    reject: t("退回申请", "Reject request"),
    withdraw: t("撤回申请", "Withdraw request"),
  }[action]
  const save = useSubmit(async (f, key) => {
    const reason = String(f.get("reason")).trim()
    const result = request
      ? await api<Application>("periods", {
          key,
          data: {
            operation: action,
            through: s.through,
            reason,
            digest: s.digest,
            target: unlock ? r?.id : undefined,
            acknowledged: f.has("ack"),
          },
        })
      : await api<Application>("periods/" + r!.id + "/decide", {
          version: r!.version,
          key,
          data: { decision: action, comment: reason, digest: s.digest },
        })
    notice(result.number + " · " + state(result, t))
    close()
    refresh()
    navigate("/periods/" + result.id)
  })
  return (
    <Modal title={title} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <div>
            <h3>{workspace.name}</h3>
            <p>
              {dates(s, t)} · {s.count} {t("张凭证", "vouchers")} · {t("全部币种", "All currencies")}
            </p>
          </div>
          {action === "withdraw" || action === "reject" ? (
            <Flag>{t("当前锁定范围保持不变。", "The current posting cutoff will stay in effect.")}</Flag>
          ) : (
            <Flag danger={unlock}>
              {unlock
                ? t(
                    "批准后可在这段日期补录，原版本保留。",
                    "Approval allows late postings in this period and preserves the prior copy.",
                  )
                : t(
                    "批准后，截止日及以前的开立、更正、预提和收付都会被锁定。",
                    "Approval locks all billing, adjustments, accruals and settlements through the cutoff.",
                  )}
              {!unlock &&
                s.through === day() &&
                " " + t("含今天剩余时间。", "This includes the rest of today.")}
            </Flag>
          )}
          {action === "close" && !!s.inferred && (
            <label className="check">
              <input type="checkbox" name="ack" required />
              {t(
                "已核对 " + s.inferred + " 张凭证的推定业务日",
                "I checked the inferred dates on " + s.inferred + " vouchers",
              )}
            </label>
          )}
          <label>
            {request ? t("申请依据", "Reason and evidence") : t("处理意见", "Review note")}
            <textarea name="reason" rows={3} maxLength={500} required autoFocus />
          </label>
          <small>
            {t("版本摘要", "Review digest")} · {s.digest.slice(0, 16)}
          </small>
        </div>
        <FormFooter
          busy={save.busy}
          close={close}
          error={save.error}
          danger={unlock || action === "reject"}
          submit={request ? t("提交申请", "Submit request") : title}
        />
      </form>
    </Modal>
  )
}
