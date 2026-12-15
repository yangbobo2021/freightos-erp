// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Settings2 } from "lucide-react"
import { useApp, useLang } from "../api"
import { Card } from "../panels"
import { Flag, FormFooter, Modal, useSubmit } from "../ui"
import type { Pair } from "../companion/types"

export const places = {
  database: ["机构数据库", "Office database"],
  files: ["独立文件存储", "Private file store"],
  s3: ["S3 版本存储", "Versioned S3"],
} satisfies Record<string, Pair>
export type Place = keyof typeof places
export type Rule = {
  version: number
  storage: Place
  archive_days: number | null
  retention_days: number | null
  immutable: boolean
  available: Place[]
}
export function Reason() {
  const { t } = useLang()
  return (
    <label>
      {t("办理依据", "Reason")}
      <textarea name="reason" rows={2} maxLength={400} required />
    </label>
  )
}
function Settings({ rule, close }: { rule: Rule; close: () => void }) {
  const { api, workspace, refresh, notice } = useApp()
  const { t } = useLang()
  const [store, select] = useState(rule.storage)
  const [immutable, lock] = useState(rule.immutable)
  const submit = useSubmit(async (form, key) => {
    const day = (name: string) => (form.get(name) === "" ? null : Number(form.get(name)))
    const archive_days = day("archive_days")
    const retention_days = day("retention_days")
    if (archive_days !== null && retention_days !== null && archive_days >= retention_days)
      throw Error(t("归档日期须早于保留到期日。", "Set archiving before the retention term ends."))
    await api("evidence/policy", {
      method: "PUT",
      key,
      version: rule.version,
      data: {
        storage: store,
        immutable: store === "s3" && immutable,
        archive_days,
        retention_days,
        reason: form.get("reason"),
      },
    })
    notice(t("留存策略已更新", "Retention policy updated"))
    refresh()
    close()
  })
  return (
    <Modal title={t("调整留存策略", "Edit retention policy")} close={close} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <strong>
            {workspace.name} · v{rule.version}
          </strong>
          <label>
            {t("归档位置", "Archive location")}
            <select name="storage" value={store} onChange={(e) => select(e.target.value as Place)}>
              {(Object.keys(places) as Place[]).map((p) => (
                <option key={p} value={p} disabled={!rule.available.includes(p)}>
                  {t(...places[p])}
                  {!rule.available.includes(p) && t(" · 部署未启用", " · Unavailable")}
                </option>
              ))}
            </select>
          </label>
          {store === "s3" && (
            <>
              <label className="check">
                <input type="checkbox" checked={immutable} onChange={(e) => lock(e.target.checked)} />
                {t("按对象版本锁定，启用不可变保留", "Use immutable retention with Object Lock")}
              </label>
              {immutable && (
                <Flag>
                  {t(
                    "须先在存储桶启用对象锁。合规锁定期内，即使修改机构策略也无法提前移除。",
                    "Enable Object Lock on the bucket first. Compliance retention cannot be shortened by changing this policy.",
                  )}
                </Flag>
              )}
            </>
          )}
          <label>
            {t("收件几天后归档", "Archive after days")}
            <input
              type="number"
              min="0"
              max="36500"
              name="archive_days"
              placeholder={t("留空仅手动归档", "Leave blank for manual archiving")}
              defaultValue={rule.archive_days ?? ""}
            />
            <small>
              {t(
                "填 0 表示下次运行归档批次即可处理。",
                "Use 0 for eligibility on the next archive run.",
              )}
            </small>
          </label>
          <label>
            {t("最短保留天数", "Minimum retention in days")}
            <input
              type="number"
              min="1"
              max="36500"
              name="retention_days"
              placeholder={t("留空禁止处置", "Blank prevents disposal")}
              defaultValue={rule.retention_days ?? ""}
              required={store === "s3" && immutable}
            />
            <small>
              {t(
                "按收件时刻计算。到期后仍需逐件确认和执行。",
                "Measured from receipt. Expiry still requires individual approval and a disposal run.",
              )}
            </small>
          </label>
          <Reason />
          <Flag>
            {t(
              "已归档文件保留原位置，冻结继续生效，已承诺的期限不会缩短。待处置记录需取消后按新策略重核。",
              "Existing archives remain in place. Holds and promised terms are preserved. Cancel and reassess pending disposals under the new policy.",
            )}
          </Flag>
          <label className="check">
            <input type="checkbox" name="confirmed" required />
            {t("我已核对适用机构、期限和影响", "I reviewed this office, term and impact")}
          </label>
        </div>
        <FormFooter close={close} {...submit} submit={t("确认更新", "Update policy")} />
      </form>
    </Modal>
  )
}
export function Policy({ rule }: { rule: Rule }) {
  const { workspace } = useApp(),
    { t } = useLang()
  const [edit, setEdit] = useState(false)
  function after(n: number) {
    return t(n + " 天", n + (n === 1 ? " day" : " days"))
  }
  return (
    <Card
      title={
        <>
          {t("机构策略", "Office policy")} <small>v{rule.version}</small>
        </>
      }
      actions={
        workspace.role === "admin" && (
          <button className="btn tiny" onClick={() => setEdit(true)}>
            <Settings2 size={14} />
            {t("调整留存策略", "Edit retention policy")}
          </button>
        )
      }
    >
      <dl className="vault-stats">
        <div>
          <dt>{t("归档位置", "Archive location")}</dt>
          <dd>{t(...places[rule.storage])}</dd>
        </div>
        <div>
          <dt>{t("收件后归档", "Archive after")}</dt>
          <dd>
            {rule.archive_days === null
              ? t("仅手动", "Manual only")
              : rule.archive_days === 0
                ? t("下次批次", "Next run")
                : after(rule.archive_days)}
          </dd>
        </div>
        <div>
          <dt>{t("最短保留期限", "Minimum term")}</dt>
          <dd>
            {rule.retention_days === null ? t("禁止处置", "No disposal") : after(rule.retention_days)}
          </dd>
        </div>
        <div>
          <dt>{t("不可变保留", "Immutable retention")}</dt>
          <dd>{rule.immutable ? t("合规锁定", "Compliance lock") : t("未启用", "Off")}</dd>
        </div>
      </dl>
      {!rule.available.includes(rule.storage) && (
        <Flag danger>
          {t(
            "当前部署无法连接指定归档位置，请联系部署人员。",
            "Archive location unavailable. Contact your deployment team.",
          )}
        </Flag>
      )}
      {edit && <Settings rule={rule} close={() => setEdit(false)} />}
    </Card>
  )
}
