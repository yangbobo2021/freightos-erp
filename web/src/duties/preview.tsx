// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { ArrowRight, CheckCircle2, RefreshCcw } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { roles, timestamp } from "../labels"
import { Modal, FormFooter, Flag, Load, useSubmit } from "../ui"
import {
  type Row,
  type Proposal,
  type Receipt,
  type Copy,
  type Candidate,
  type Owner,
  handle,
  select,
} from "./data"
import { Trail } from "./line"

function Pair({ previous, recipient }: { previous: Owner; recipient: Candidate | null }) {
  const { t } = useLang()
  return (
    <div className="duty-pair">
      <div>
        <small>
          {t("原负责人", "From")} · {t(...roles[previous.role])}
        </small>
        <strong>{handle(previous)}</strong>
      </div>
      <ArrowRight size={18} aria-hidden />
      <div>
        {recipient ? (
          <>
            <small>
              {t("接手人", "To")} · {t(...roles[recipient.role])}
            </small>
            <strong>{handle(recipient)}</strong>
            <small>
              {t("接手前后在办数", "Open items before and after")} {recipient.before} → {recipient.after}
            </small>
          </>
        ) : (
          t("未选择接手人", "No recipient selected")
        )}
      </div>
    </div>
  )
}

type Close = { close: () => void }
export function Preview({
  member,
  items,
  close,
  done,
}: { member: Owner; items: Row[]; done: (r: Receipt) => void } & Close) {
  const { api } = useApp(),
    { t } = useLang()
  const [recipient, pick] = useState<number>(),
    [plan, show] = useState<Proposal>(),
    [issue, setIssue] = useState(""),
    [tick, reload] = useState(0),
    [reason, edit] = useState("")
  const [pending, wait] = useState(true)
  const [showError, showFail] = useState(true)
  const refresh = (id?: number) => {
    showFail(false)
    wait(true)
    pick(id)
    setIssue("")
    reload((n) => n + 1)
  }
  useEffect(() => {
    const ctrl = new AbortController()
    api<Proposal>("duty-transfers/preview", {
      data: { previous: member.id, recipient, items: select(items) },
      signal: ctrl.signal,
    })
      .then((p) => {
        if (!ctrl.signal.aborted) {
          show(p)
          wait(false)
        }
      })
      .catch((e: Error) => {
        if (!ctrl.signal.aborted) {
          show(undefined)
          setIssue(e.message)
          wait(false)
        }
      })
    return () => ctrl.abort()
  }, [api, items, member.id, recipient, tick])
  const target = plan?.recipient
  const { run, busy, error } = useSubmit(async (_, key) => {
    if (!plan || pending || !target) return
    showFail(true)
    if (!reason.trim()) throw new Error(t("请填写交接依据。", "Enter a handover reason."))
    const result = await api<Receipt>("duty-transfers", {
      key,
      data: {
        previous: member.id,
        recipient: target.id,
        reason: reason.trim(),
        items: select(plan.items),
        digest: plan.digest,
      },
    })
    done(result)
  })
  return (
    <Modal title={t("预览交接", "Preview handover")} close={close} locked={busy} size="large">
      {!plan ? (
        <div className="modal-body">
          <Load error={issue} retry={() => refresh()} />
        </div>
      ) : (
        <form onSubmit={run}>
          <div className="modal-body stack">
            <Pair previous={plan.previous} recipient={plan.recipient} />
            {plan.candidates.length === 0 ? (
              <Flag danger>
                {t(
                  "这批工作没有合适的接手人。请按业务类型分批交接，或先补足相应岗位。",
                  "No colleague qualifies for this combination. Split the items by work type or review office roles.",
                )}
              </Flag>
            ) : (
              <>
                <label>
                  {t("接手人", "Recipient")}
                  <select
                    value={recipient ?? target?.id ?? ""}
                    onChange={(e) => refresh(Number(e.target.value))}
                    required
                    disabled={busy || pending}
                  >
                    {!target && (
                      <option disabled value="">
                        {t("请选择接手人", "Select a recipient")}
                      </option>
                    )}
                    {plan.candidates.map((c) => (
                      <option key={c.id} value={c.id}>
                        {handle(c)} · {t(...roles[c.role])} · {c.before} → {c.after}
                        {c.away
                          ? t(" · 有离岗安排", " · Away")
                          : c.id === plan.recommended
                            ? t(" · 建议", " · Suggested")
                            : ""}
                      </option>
                    ))}
                  </select>
                  <small className="hint">
                    {t(
                      "仅列出能办理全部所选工作的本机构同事。优先建议在岗、岗位相同且在办较少的人选。在办数含团队任务和须回原业务办理的工作。",
                      "Only colleagues eligible for every selected item appear. Suggestions favor availability, the same role and fewer open items. Counts include team and source-controlled work.",
                    )}
                  </small>
                </label>
                {target?.away && (
                  <Flag danger>
                    {t(
                      "接手人有离岗安排，请先确认实际到岗情况。",
                      "This colleague has an absence recorded. Confirm availability first.",
                    )}
                  </Flag>
                )}
                <label>
                  {t("交接依据", "Reason for handover")}
                  <textarea
                    rows={2}
                    maxLength={400}
                    required
                    value={reason}
                    onChange={(e) => edit(e.target.value)}
                    disabled={busy}
                    placeholder={t(
                      "例如，航线轮岗，按当班清单交接",
                      "For example, team rotation for this trade lane",
                    )}
                  />
                </label>
              </>
            )}
            <div>
              <strong>
                {t("所选工作 · ", "Selected work · ")}
                {plan.items.length}
              </strong>
              <p className="hint">
                {t(
                  "保留原期限、签发记录和经办凭据。确认将立即改派以下工作。",
                  "Confirming reassigns these items. Deadlines, issued records and original authors are preserved.",
                )}
              </p>
              <Trail rows={plan.items} />
            </div>
          </div>
          {error && showError && (
            <div className="duty-renew">
              <button
                type="button"
                className="btn tiny"
                disabled={busy || pending}
                onClick={() => refresh(target?.id)}
              >
                <RefreshCcw size={13} />
                {t("重新预览", "Refresh preview")}
              </button>
            </div>
          )}
          {target ? (
            <FormFooter
              busy={busy}
              submit={t("确认交接", "Confirm handover")}
              waiting={pending ? t("正在更新", "Updating") : undefined}
              error={showError ? error : ""}
              close={close}
            />
          ) : (
            <footer className="form-footer">
              <div className="actions">
                <button type="button" className="btn" onClick={close}>
                  {t("返回清单", "Back to list")}
                </button>
              </div>
            </footer>
          )}
        </form>
      )}
    </Modal>
  )
}

export function ReceiptView({ id, close }: { id: number } & Close) {
  const { t } = useLang()
  const state = useQuery<Copy>("duty-transfers/" + id)
  const data = state.data
  return (
    <Modal title={t("交接凭据", "Handover record")} close={close} size="large">
      <div className="modal-body stack">
        {data ? (
          <>
            <div className="actions">
              <CheckCircle2 size={17} className="accent" />
              <strong>{data.number}</strong>
              <small>{timestamp(data.created_at)}</small>
            </div>
            <Pair previous={data.previous} recipient={data.recipient} />
            <div className="duty-note">
              <strong>
                {t("经办主管", "Authorized by")} · {handle(data.actor)}
              </strong>
              <p>{data.reason}</p>
              <small>
                {data.recommended === data.recipient.id
                  ? t("采用建议人选", "Suggested recipient used")
                  : t("主管另选接手人", "Recipient selected manually")}
              </small>
            </div>
            <div>
              <strong>
                {t("交接时的工作", "Items at handover")} · {data.count}
              </strong>
              <p className="hint">
                {t(
                  "记录保留交接时的内容，编号链接至最新业务。",
                  "This snapshot shows the handover. Links open current records.",
                )}
              </p>
              <Trail rows={data.items} />
            </div>
          </>
        ) : (
          <Load {...state} />
        )}
      </div>
      <footer className="form-footer">
        <div className="actions">
          <button className="btn primary" onClick={close}>
            {t("完成", "Done")}
          </button>
        </div>
      </footer>
    </Modal>
  )
}
