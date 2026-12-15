// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Archive, LockKeyhole, Undo2 } from "lucide-react"
import { Link } from "react-router-dom"
import { useApp, useLang, useQuery } from "../api"
import { Flag, FormFooter, Load, Modal, useSubmit } from "../ui"
import { term, instant, Original, type FileInfo } from "../companion/facts"
import { pagePath, type Pair } from "../companion/types"
import { places, Reason, type Place, type Rule } from "./rules"

export type Item = FileInfo & {
  target: number
  resource: string
  received: string
  storage: Place
  hold: string
  locked_until?: string
  deadline?: string
  pending: boolean
  pending_policy?: number
  policy: number
  due: boolean
  disposal?: string
}
const verbs = {
  archive: ["归档副本", "Archive copy"],
  hold: ["冻结处置", "Place hold"],
  release: ["解除冻结", "Release hold"],
  schedule: ["安排处置", "Schedule disposal"],
  cancel: ["取消处置", "Cancel disposal"],
} satisfies Record<string, Pair>
type Action = keyof typeof verbs
const actions = {
  retain: ["收取原件", "Retained"],
  archive: ["已归档", "Archived"],
  hold: ["已冻结", "Held"],
  release: ["已解冻", "Released"],
  scheduled: ["已安排处置", "Disposal scheduled"],
  cancelled: ["已取消处置", "Disposal cancelled"],
  disposed: ["已处置", "Disposed"],
} satisfies Record<string, Pair>
type DetailRow = Item & {
  source?: string
  events: {
    action: keyof typeof actions
    actor__username?: string
    created_at: string
    reason: string
  }[]
}
export function status(row: Item): Pair {
  if (row.disposed) return actions.disposed
  if (row.held) return actions.hold
  if (row.pending) return ["待处置", "Pending disposal"]
  if (row.disposal) return ["到期可复核", "Eligible for review"]
  if (row.archived) return actions.archive
  return row.due ? ["已到归档日", "Archive due"] : ["留存中", "Retained"]
}
function Decision({
  row,
  rule,
  action,
  close,
}: {
  row: DetailRow
  rule: Rule
  action: Action
  close: () => void
}) {
  const { api, workspace, refresh, notice } = useApp(),
    { t, lang } = useLang()
  const change = useSubmit(async (form, key) => {
    await api("evidence/retained/" + row.uid, {
      version: row.version,
      key,
      data: {
        action,
        policy: row.policy,
        reason: form.get("reason"),
        ...(action === "schedule" ? { confirm: row.disposal } : {}),
      },
    })
    notice(t("留存记录已更新", "Retention updated"))
    refresh()
    close()
  })
  const message = {
    hold: t(
      "本份副本将禁止处置。已安排的处置会同时撤回，仍可按策略归档。",
      "This prevents disposal and withdraws any pending request. Archiving remains possible.",
    ),
    release: t(
      "解除冻结不缩短保留期，也不会恢复之前撤回的处置安排。",
      "This preserves the retention term. A withdrawn disposal will not resume.",
    ),
    schedule: t(
      "仅安排处置此留存副本。执行批次会复核权限和版本，执行后副本不可恢复。业务原件和备份另行保存。",
      "Schedule this copy only. The worker rechecks permissions and versions before irreversible disposal. Business originals and backups are separate.",
    ),
    cancel: t(
      "撤回待执行的处置，已归档的副本仍会保留。",
      "Withdraw the request and keep the archived copy.",
    ),
    archive:
      t(
        "本次归档并复读核验，已有冻结和保留期限继续生效。归档位置为 ",
        "Verify the archive by reading it back. Holds and retention remain in force. Location · ",
      ) + t(...places[rule.storage]),
  }
  return (
    <Modal title={t(...verbs[action])} close={close} locked={change.busy}>
      <form onSubmit={change.run}>
        <div className="modal-body stack vault-text">
          <strong>
            {workspace.name} · {row.name}
          </strong>
          <small>
            {t("原件", "Original")} v{row.version} · {t("策略", "Policy")} v{row.policy}
          </small>
          <code>SHA-256 · {row.sha256}</code>
          {row.deadline && (
            <p>
              {t("最早到期", "Earliest expiry")} · {instant(row.deadline, workspace.time_zone, lang)} ·{" "}
              {workspace.time_zone}
            </p>
          )}
          <Flag>{message[action]}</Flag>
          {action === "schedule" && (
            <small>
              {t("处置预览摘要", "Disposal digest")} · <code>{row.disposal}</code>
            </small>
          )}
          <Reason />
          {(action === "release" || action === "schedule") && (
            <label className="check">
              <input name="confirmed" type="checkbox" required />
              {t("我已核对原件、期限及处理影响", "I reviewed the original, term and impact")}
            </label>
          )}
        </div>
        <FormFooter
          close={close}
          {...change}
          danger={action === "schedule"}
          submit={t("确认", "Confirm")}
        />
      </form>
    </Modal>
  )
}

function Body({ row, rule }: { row: DetailRow; rule: Rule }) {
  const { workspace, refresh } = useApp(),
    { t, lang } = useLang()
  const [op, set] = useState<Action>()
  const source = row.source
  const when = (v: string) => instant(v, workspace.time_zone, lang)
  const path = source ? pagePath({ kind: source, id: row.target }) : null
  const name = (source ? t(...term(source)) : row.resource) + " #" + row.target
  const choices: Action[] = row.disposed ? [] : [row.held ? "release" : "hold"]
  if (!row.archived && !row.disposed) choices.push("archive")
  if (row.disposal) choices.push("schedule")
  if (row.pending) choices.push("cancel")
  return (
    <div className="stack vault-text">
      <div className="vault-heading">
        {path ? (
          <Link className="link" to={path}>
            {name}
          </Link>
        ) : (
          <strong>{name}</strong>
        )}
        <small>
          {t(...status(row))} · v{row.version}
        </small>
      </div>
      <Original
        path={source ? "evidence/" + source + "/" + row.target : undefined}
        row={row}
        key={row.uid + "." + row.version}
        inventory
      />
      <dl className="vault-stats detail">
        <div>
          <dt>{t("当前位置", "Current location")}</dt>
          <dd>{t(...places[row.storage])}</dd>
        </div>
        <div>
          <dt>{t("收件时间", "Received")}</dt>
          <dd>{when(row.received)}</dd>
        </div>
        <div>
          <dt>{t("最早到期", "Earliest expiry")}</dt>
          <dd>{row.deadline ? when(row.deadline) : t("禁止处置", "No disposal")}</dd>
        </div>
        {row.archived && (
          <div>
            <dt>{t("归档时间", "Archived")}</dt>
            <dd>{when(row.archived)}</dd>
          </div>
        )}
        {row.locked_until && (
          <div>
            <dt>{t("对象锁期限", "Locked until")}</dt>
            <dd>{when(row.locked_until)}</dd>
          </div>
        )}
        {row.disposed && (
          <div>
            <dt>{t("处置时间", "Disposed")}</dt>
            <dd>{when(row.disposed)}</dd>
          </div>
        )}
      </dl>
      {row.held && (
        <Flag>
          {t("冻结依据", "Reason for hold")} · {row.hold}
        </Flag>
      )}
      {row.pending && row.pending_policy !== row.policy && (
        <Flag danger>
          {t(
            "处置依据的策略已变更，请取消后重新核对。",
            "The policy changed. Cancel the pending disposal and review again.",
          )}
        </Flag>
      )}
      {row.policy === rule.version ? (
        <div className="actions">
          {choices.map((action) => (
            <button key={action} className="btn" onClick={() => set(action)}>
              {action === "archive" ? (
                <Archive size={15} />
              ) : action === "hold" ? (
                <LockKeyhole size={15} />
              ) : action === "cancel" ? (
                <Undo2 size={15} />
              ) : null}
              {t(...verbs[action])}
            </button>
          ))}
        </div>
      ) : (
        <Flag danger>
          {t("请刷新策略后重新核对。", "Refresh to recheck the policy.")}{" "}
          <button className="link plain" onClick={refresh}>
            {t("刷新", "Refresh")}
          </button>
        </Flag>
      )}
      <section>
        <h3>{t("办理记录", "Custody history")}</h3>
        <ol className="vault-events">
          {row.events.map((e, i) => (
            <li key={i}>
              <strong>{t(...actions[e.action])}</strong>
              <small>
                {e.actor__username || t("系统", "System")} · {when(e.created_at)}
              </small>
              {e.reason && <p>{e.reason}</p>}
            </li>
          ))}
        </ol>
      </section>
      {op && <Decision rule={rule} row={row} action={op} close={() => set(undefined)} />}
    </div>
  )
}
export function Detail({ uid, rule }: { uid: string; rule: Rule }) {
  const { t } = useLang()
  const valid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(uid)
  const result = useQuery<DetailRow>(valid ? "evidence/retained/" + uid : null)
  if (!valid) return <Flag danger>{t("原件编号无效", "Invalid original ID")}</Flag>
  if (!result.data) return <Load {...result} />
  return (
    <Body
      key={uid + "." + result.data.version + "." + result.data.policy}
      row={result.data}
      rule={rule}
    />
  )
}
