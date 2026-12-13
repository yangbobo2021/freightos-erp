// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { useLang, useApp } from "../api"
import type { Entry } from "../directory/data"
import { Picker } from "../directory/picker"
import { Modal, Flag, FormFooter, useSubmit, DetailList } from "../ui"
import { Profile, SelectScope, Terms, type Connection, type Offer } from "./scope"

export type EditLink =
  { action: "invite" | "join" } | { action: "confirm" | "close" | "inspect"; row: Connection }

export function Agreement({
  edit,
  close,
  done,
}: {
  edit: EditLink
  close: () => void
  done: (row: Connection) => void
}) {
  const { t, lang } = useLang()
  const { api, workspace, geography, refresh, notice } = useApp()
  const [agent, pick] = useState<Entry>()
  const [proposal, set] = useState<{ offer: Offer; code: string }>()
  const { action } = edit
  const row = "row" in edit ? edit.row : null
  const ask = action === "invite",
    check = action === "join" && !proposal
  const title = ask
    ? t("发起授权", "Invite office")
    : action === "join"
      ? t("接收邀请", "Review invitation")
      : action === "confirm"
        ? t("核准交接授权", "Confirm connection")
        : action === "close"
          ? t("终止授权", "End connection")
          : t("授权详情", "Connection details")
  const submit = useSubmit(async (form, key) => {
    if (check) {
      const code = String(form.get("code")).trim()
      const offer = await api<Offer>("office-links/check", { key, data: { code } })
      set({ offer, code })
      return
    }
    const data = { ...Object.fromEntries(form) }
    if (ask || proposal) {
      if (!agent) throw new Error(t("请选择本地代理档案", "Choose a local agent record"))
      if (!form.getAll("modes").length)
        throw new Error(t("请至少选一种运输方式", "Choose at least one mode"))
      Object.assign(data, {
        agent: agent.id,
        modes: form.getAll("modes"),
        fields: form.getAll("fields"),
      })
      if (ask) data.target = String(data.target).trim().toUpperCase()
      else if (proposal) data.code = proposal.code
    }
    const item = await api<Connection>(
      "office-links" + (row ? "/" + row.id + "/" + action : proposal ? "/join" : ""),
      { key, data, version: row?.version || proposal?.offer.version },
    )
    refresh()
    notice(
      ask
        ? t("已生成邀请", "Invitation created")
        : proposal
          ? t("等待发方核准", "Awaiting issuer confirmation")
          : t("授权已更新", "Connection updated"),
    )
    done(item)
  })
  return (
    <Modal title={title} close={close} locked={submit.busy} size="large">
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          {check && (
            <>
              <Flag>
                {t(
                  "仅限同一套系统内指定机构接收。请通过已有联系方式向发方核实邀请。",
                  "Only the named office on this installation can accept. Verify with the sender through a known channel.",
                )}
              </Flag>
              <label>
                {t("邀请核对码", "Invitation code")}
                <input name="code" required maxLength={36} autoComplete="off" />
              </label>
            </>
          )}
          {ask && (
            <div className="form-grid">
              <label>
                {t("关系", "Relationship")}
                <select name="kind">
                  <option value="group">{t("集团内部", "Same group")}</option>
                  <option value="agent">{t("合作代理", "Agency")}</option>
                </select>
              </label>
              <label>
                {t("收件机构代码", "Destination office code")}
                <input name="target" minLength={2} maxLength={24} required />
              </label>
              <label>
                {t("收件国家或地区", "Destination country or region")}
                <select name="country" defaultValue="" required>
                  <option value="">{t("请选择", "Select")}</option>
                  {Object.entries(geography?.countries || {}).map(([k, v]) => (
                    <option value={k} key={k}>
                      {k} · {v[lang]}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("有效至", "Valid through")} · {workspace.time_zone}
                <input type="date" name="until" required />
              </label>
            </div>
          )}
          {proposal && <Profile link={proposal.offer} />}
          {(ask || proposal) && (
            <>
              <div className="xl-agent">
                <p>{t("本地档案须有代理角色", "Use a local record with an agent role")}</p>
                <Picker slot="agent" title={t("代理", "agent")} picked={agent} choose={pick} />
                <Link to="/customers" className="link" target="_blank" rel="noopener">
                  {t("管理往来单位", "Manage parties")}
                </Link>
              </div>
              <SelectScope scope={proposal?.offer.scope} select={proposal?.offer.scope} />
            </>
          )}
          {row && (
            <>
              <Profile link={row} />
              <DetailList
                items={[
                  [
                    t("本地代理", "Local agent"),
                    [row.agent.number, row.agent.name, row.agent.registration]
                      .filter(Boolean)
                      .join(" · "),
                  ],
                  [t("授权编号", "Connection"), row.number],
                ]}
              />
              <Terms scope={row.scope} />
              {JSON.stringify(row.offer) !== JSON.stringify(row.scope) && (
                <details>
                  <summary>{t("查看最初邀请", "Review original offer")}</summary>
                  <Terms scope={row.offer} />
                </details>
              )}
              {row.code && (
                <>
                  <Flag>
                    {t(
                      "请通过已有联系方式将核对码交给对方主管。接收期限为七天，且须在授权有效期内。",
                      "Share the code with the other lead through a known channel. Accept within seven days and before the agreement expires.",
                    )}
                  </Flag>
                  <label>
                    {t("邀请核对码", "Invitation code")}
                    <input readOnly value={row.code} onFocus={(e) => e.target.select()} />
                  </label>
                </>
              )}
            </>
          )}
          {action === "confirm" && (
            <Flag>
              {t(
                "请核对实际收件机构和缩减后的字段范围，确认后才能交接。",
                "Verify the actual destination and agreed fields before approval.",
              )}
            </Flag>
          )}
          {action === "close" && (
            <Flag danger>
              {t(
                "终止后双方不能继续交接，既有记录保留。",
                "Both offices will lose transfer rights. Existing records remain.",
              )}
            </Flag>
          )}
          {!ask && !check && action !== "inspect" && (
            <label>
              {action === "close"
                ? t("终止原因", "Reason for ending")
                : t("核验依据", "Verification evidence")}
              <textarea name="evidence" required minLength={3} maxLength={500} />
            </label>
          )}
        </div>
        {action === "inspect" ? (
          <footer className="form-footer">
            <button type="button" className="btn" onClick={close}>
              {t("关闭", "Close")}
            </button>
          </footer>
        ) : (
          <FormFooter
            {...submit}
            close={close}
            danger={action === "close"}
            submit={
              check
                ? t("核对邀请", "Check invitation")
                : proposal
                  ? t("同意并送审", "Accept for approval")
                  : title
            }
          />
        )}
      </form>
    </Modal>
  )
}
