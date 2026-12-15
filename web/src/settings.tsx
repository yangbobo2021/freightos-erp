// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Users, UserPlus, Settings2, KeyRound, Sparkles, ShieldCheck } from "lucide-react"
import { useApp, useLang, useQuery } from "./api"
import { Link } from "react-router-dom"
import { availability, ModelCheck, providerTitle } from "./companion/model"
import { roles, timestamp, finance, ops, leads } from "./labels"
import { Flag, FormFooter, Heading, Modal, Status, useSubmit, Load } from "./ui"
import { policies } from "./billing/basis"
import { OfficePanel } from "./offices"
import { Card, Copy } from "./panels"
import { ActionForm, type Operation } from "./editor"
import type { Member, Role } from "./types"
import type { Book } from "./duties/data"
interface Invite {
  id: number
  role: Role
  expires_at: string
}
type Close = { close: () => void }
const configureGlm = ".venv/bin/python -I scripts/configure_glm.py"

function RolePicker({ role }: { role: Role }) {
  const { t } = useLang()
  const { workspace } = useApp()
  return (
    <label>
      {t("岗位权限", "Role")}
      <select name="role" defaultValue={role}>
        {!workspace.roles.includes(role) && (
          <option value={role}>
            {t(...roles[role])} · {t("扩展已停用", "Extension disabled")}
          </option>
        )}
        {workspace.roles.map((key) => (
          <option key={key} value={key}>
            {t(...roles[key])}
          </option>
        ))}
      </select>
    </label>
  )
}

function TeamForm({ member, close }: { member?: Member } & Close) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp()
  const check = useQuery<Book>(member ? "duties/" + member.id : null)
  const [link, save] = useState("")
  const submit = useSubmit(async (form) => {
    const role = form.get("role")
    if (member) {
      await api("team", {
        version: member.version,
        data: { action: "member", role, active: form.has("active"), id: member.id },
      })
      notice(t("权限已更新", "Permissions updated"))
      refresh()
      close()
    } else {
      const { token } = await api<{ token: string }>("team", { data: { action: "invite", role } })
      save(window.location.origin + "/#invite=" + token)
      refresh()
    }
  })
  return (
    <Modal
      title={member ? t("调整成员权限", "Edit member") : t("邀请成员", "Invite member")}
      close={close}
      locked={submit.busy}
      size="compact"
    >
      {link ? (
        <div className="modal-body stack">
          <Flag>
            {t(
              "该链接只展示一次，24 小时内可使用一次。请通过可信渠道交给受邀人。",
              "Shown once, valid for 24 hours and one use. Share it privately with the invited person.",
            )}
          </Flag>
          <label>
            {t("邀请链接", "Invitation link")}
            <input value={link} readOnly onFocus={(e) => e.target.select()} />
          </label>
          {["localhost", "127.0.0.1"].includes(window.location.hostname) && (
            <small>
              {t(
                "当前服务仅供本机访问，需在这台电脑的独立浏览器会话中打开。",
                "This local link works only in a separate session on this computer.",
              )}
            </small>
          )}
          <div className="actions">
            <Copy value={link} label={t("复制链接", "Copy link")} />
            <button className="btn primary" onClick={close}>
              {t("完成", "Done")}
            </button>
          </div>
        </div>
      ) : (
        <form onSubmit={submit.run}>
          <div className="modal-body stack">
            {member && (
              <h3>
                {member.name} · @{member.username}
              </h3>
            )}
            <RolePicker role={member?.role || "viewer"} />
            {member && check.data && check.data.count > 0 && (
              <Flag>
                {t(
                  "当前有 " + check.data.count + " 项在办工作或待复核记录。调岗或停用后仍可办理交接。",
                  check.data.count +
                    " open items or reviews remain. Handover is available after a role change or deactivation.",
                )}{" "}
                <Link className="link" to={"/duties/" + member.id} onClick={close}>
                  {t("核对在办", "Review work")}
                </Link>
              </Flag>
            )}
            {member && check.error && (
              <Flag danger>
                {t(
                  "暂时无法统计在办工作，可先保存权限变更，再到岗位交接核对。",
                  "Work counts unavailable. You can update access now and check the handover later.",
                )}
              </Flag>
            )}
            {member && (
              <label className="check">
                <input type="checkbox" name="active" defaultChecked={member.active} />
                {t("允许访问当前空间", "Allow access to this workspace")}
              </label>
            )}
            <Flag>
              {t(
                "操作和只读岗位无法查看系统运价、报价和账款。邮件、原件、备注和任务对团队可见，请勿写入受限价格。",
                "Operations and viewers cannot open pricing or billing. Mail, documents, notes and tasks remain visible to the team. Keep restricted prices out of them.",
              )}
            </Flag>
          </div>
          <FormFooter
            busy={submit.busy}
            error={submit.error}
            submit={member ? t("保存", "Save") : t("生成邀请链接", "Create link")}
            close={close}
          />
        </form>
      )}
    </Modal>
  )
}
export function Password({ close }: Close) {
  const { t } = useLang(),
    { api, reloadSession, notice } = useApp()
  const submit = useSubmit(async (form) => {
    if (form.get("password") !== form.get("repeat"))
      throw Error(t("两次输入的密码不一致。", "The passwords do not match."))
    await api("session", {
      data: { action: "password", old: form.get("old"), password: form.get("password") },
    })
    notice(t("密码已更新", "Password changed"))
    reloadSession()
    close()
  })
  return (
    <Modal title={t("修改密码", "Change password")} close={close} size="compact" locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <label>
            {t("原密码", "Current password")}
            <input name="old" type="password" autoComplete="current-password" required />
          </label>
          <label>
            {t("新密码", "New password")}
            <input
              name="password"
              type="password"
              autoComplete="new-password"
              required
              minLength={10}
              maxLength={256}
            />
          </label>
          <label>
            {t("确认新密码", "Confirm password")}
            <input
              name="repeat"
              type="password"
              autoComplete="new-password"
              required
              minLength={10}
              maxLength={256}
            />
          </label>
        </div>
        <FormFooter busy={submit.busy} error={submit.error} close={close} />
      </form>
    </Modal>
  )
}
export function Settings() {
  const { t, follow } = useLang(),
    { workspace: ws, user, members, reloadSession, session } = useApp()
  const admin = ws.role === "admin"
  const provider = providerTitle(ws.ai_provider, t)
  const why = availability(ws, !!session.sandbox, t)
  useEffect(() => {
    if (window.location.hash === "#assistant-model")
      document.getElementById("assistant-model")?.scrollIntoView({ block: "center" })
  }, [])
  const invites = useQuery<Invite[]>(admin ? "invitations" : null)
  const [modal, set] = useState<Member | "invite" | "password">()
  const [action, run] = useState<Operation>()
  const close = () => set(undefined)
  return (
    <>
      <Heading
        title={t("团队与设置", "Team & settings")}
        subtitle={ws.name + " · " + t(...roles[ws.role]) + " · " + ws.time_zone}
        actions={
          <>
            {(admin || ws.role === "auditor") && (
              <Link className="btn" to="/settings/retention">
                <ShieldCheck size={15} />
                {t("原件留存", "Evidence retention")}
              </Link>
            )}
            {(ops.includes(ws.role) || ws.role === "auditor") && (
              <Link className="btn" to="/opening-shipments">
                {t("在办单票交接", "Shipment cutover")}
              </Link>
            )}
            {(finance.includes(ws.role) || ws.role === "auditor") && (
              <Link className="btn" to="/opening-balances">
                {t("期初往来", "Opening balances")}
              </Link>
            )}
            <button className="btn" onClick={() => set("password")}>
              <KeyRound size={15} />
              {t("修改密码", "Change password")}
            </button>
          </>
        }
      />
      <div className="stack">
        {follow && (
          <div className="actions">
            <span className="hint">
              {t(
                "本机为当前账号和机构单独选择了界面语言。",
                "This device uses your personal language choice for this office.",
              )}
            </span>
            <button className="btn tiny" onClick={follow}>
              {t("恢复机构默认语言", "Use office default")}
            </button>
          </div>
        )}
        {ws.training && (
          <Flag>
            {t(
              "当前为独立培训空间，包含虚构的业务示例。可从左上角切换到正式空间。",
              "This training workspace has fictional cases. Change workspace at the top left to use your own data.",
            )}
          </Flag>
        )}
        {admin && (
          <Card
            title={t("签收后计费核对", "Billing after delivery")}
            actions={<small>{policies(t)[ws.fee_policy]}</small>}
          >
            <div className="stack">
              <p>
                {t(
                  "每票签收后分别检查应收、应付。缺项可凭书面约定交由另一位财务或主管复核。已录费用仍需核销。",
                  "After delivery, check both AR and AP. A second finance officer or manager can approve a documented exception. Recorded charges still require settlement.",
                )}
              </p>
              <div>
                <button
                  className="btn"
                  onClick={() =>
                    run({
                      title: t("调整结案核对", "Adjust closeout checks"),
                      path: "team",
                      version: ws.version,
                      values: { action: "fee_policy" },
                      inputs: [
                        { key: "reason", label: t("变更依据", "Reason for change"), type: "area" },
                      ],
                      onSuccess: reloadSession,
                      body: (
                        <>
                          <Flag>
                            {t(
                              "适用于当前机构所有尚未结案的业务。收紧前请安排两位可办理的同事。",
                              "Applies to all open shipments in this office. Assign two eligible colleagues before making checks mandatory.",
                            )}
                          </Flag>
                          <label>
                            {t("未录费用时", "Missing charges")}
                            <select name="policy" defaultValue={ws.fee_policy}>
                              {Object.entries(policies(t)).map(([k, v]) => (
                                <option value={k} key={k}>
                                  {v}
                                </option>
                              ))}
                            </select>
                          </label>
                        </>
                      ),
                    })
                  }
                >
                  {t("调整结案核对", "Adjust closeout checks")}
                </button>
              </div>
            </div>
          </Card>
        )}
        {admin && (
          <Card
            title={t("付款审批", "Payment approval")}
            actions={<Status value={ws.payment_review ? "active" : "off"} />}
          >
            <div className="stack">
              <p>
                {t(
                  "启用后，应付核销必须关联已获另一位财务或主管批准的付款申请或预付凭据。请先安排两位有权限的成员。",
                  "When enabled, payables must use an approved payment request or prepayment. Assign at least two authorized finance staff or managers first.",
                )}
              </p>
              <div>
                <button
                  className="btn"
                  onClick={() =>
                    run({
                      title: ws.payment_review
                        ? t("关闭强制付款审批", "Allow direct payments")
                        : t("启用强制付款审批", "Require payment approval"),
                      path: "team",
                      values: { action: "payment_review", active: !ws.payment_review },
                      inputs: [
                        { key: "reason", label: t("变更依据", "Reason for change"), type: "area" },
                      ],
                      onSuccess: reloadSession,
                      body: (
                        <Flag>
                          {t(
                            "适用于本工作空间。已经提交的付款申请仍需处理，预收预付始终需要复核。",
                            "Applies to this workspace. Existing requests still need a decision. Advances always need independent review.",
                          )}
                        </Flag>
                      ),
                    })
                  }
                >
                  {ws.payment_review
                    ? t("关闭强制付款审批", "Allow direct payments")
                    : t("启用强制付款审批", "Require payment approval")}
                </button>
              </div>
            </div>
          </Card>
        )}
        <div className="duo">
          <Card
            title={
              <>
                <Sparkles size={17} />
                {t("业务助手", "Assistant")}
              </>
            }
            actions={<Status value={ws.ai ? "active" : "off"} />}
          >
            <div className="stack">
              <div>
                <h3>{t("本地规则引擎", "Local rules")}</h3>
                <p className="hint">
                  {t(
                    "字段提取、异常核对、进度草稿和金额汇总均可在本地运行。",
                    "Local extraction, checks, status drafts and financial summaries are always available.",
                  )}
                </p>
              </div>
              <div>
                <h3 id="assistant-model">
                  {ws.model
                    ? provider + " · " + ws.model
                    : t("外部 AI 未配置", "External AI not configured")}
                </h3>
                <p className="hint">
                  {why ||
                    t(
                      "本空间已授权。请在助手顶部选择问答模式。显示「切到 AI」时，当前使用本地规则。",
                      "Approved for this workspace. Choose the mode at the top of the assistant. If you see “Use AI”, chat is currently local.",
                    )}
                </p>
                {ws.ai_training_only && ws.training && (
                  <p className="hint">
                    {t(
                      "本机测试仅供培训空间使用，请使用虚构资料。",
                      "Local testing is limited to training workspaces. Use fictional data.",
                    )}
                  </p>
                )}
                {admin && ws.ai_local_setup && !ws.model && (
                  <div className="pf-config-help">
                    <p className="hint">
                      {t(
                        "在运行港序的电脑上，从项目目录执行下方命令，按提示输入智谱标准 API Key。请勿使用编程套餐密钥或把密钥发给助手。",
                        "Run this command from the project folder on the host computer and enter a Zhipu standard API key. Keep it out of chat. Coding Plan keys are ineligible.",
                      )}
                    </p>
                    <code>{configureGlm}</code>{" "}
                    <Copy value={configureGlm} label={t("复制命令", "Copy command")} />
                    <p className="hint">
                      {t(
                        "保存后刷新页面，在培训空间启用 glm-5.3-flash。仅使用虚构资料。",
                        "After saving, refresh the page and enable glm-5.3-flash in the training workspace. Use fictional data only.",
                      )}
                    </p>
                  </div>
                )}
                {!session.sandbox &&
                  !ws.ai_local_setup &&
                  !ws.provider &&
                  !ws.ai_training_only &&
                  admin && (
                    <p className="hint pf-config-help">
                      {t(
                        "由维护者在服务端选择服务商并配置密钥。智谱使用标准 API，编程套餐不适用。请勿在对话里粘贴密钥。",
                        "Configure the provider and key on the server. Zhipu requires the standard API. Keep credentials out of chat.",
                      )}
                      <br />
                      <code>PORTFOLD_AI_PROVIDER=bigmodel</code>
                      <br />
                      <code>PORTFOLD_GLM_API_KEY_FILE</code>
                      {t(" 或 ", " or ")}
                      <code>PORTFOLD_OPENAI_API_KEY_FILE</code>
                    </p>
                  )}
              </div>
              {admin && ws.ai && <ModelCheck key={ws.ai_provider + ":" + ws.model} />}
              {admin && ws.provider && (
                <div>
                  <button
                    className="btn"
                    onClick={() =>
                      run({
                        title: ws.ai
                          ? t("关闭外部模型", "Disable external AI")
                          : t("启用外部模型", "Enable external AI"),
                        path: "team",
                        values: { action: "ai", active: !ws.ai, provider: ws.ai_provider },
                        body: (
                          <Flag>
                            {ws.ai
                              ? t("保留本地规则功能。", "Local rules stay available.")
                              : t(
                                  "启用 " +
                                    provider +
                                    " · " +
                                    ws.model +
                                    " 后，成员可选择发送问题、相关摘要、原文或图片。调用可能产生 API 费用。请确认资料可共享。",
                                  "Members can choose to send questions, summaries, text or images to " +
                                    provider +
                                    " · " +
                                    ws.model +
                                    ". Check sharing permissions and possible API costs.",
                                )}
                          </Flag>
                        ),
                        onSuccess: reloadSession,
                      })
                    }
                  >
                    {ws.ai
                      ? t("关闭外部模型", "Disable external AI")
                      : t("启用外部模型", "Enable external AI")}
                  </button>
                </div>
              )}
            </div>
          </Card>
          <Card
            title={
              <>
                <ShieldCheck size={17} />
                {t("处理方式", "How work is handled")}
              </>
            }
          >
            <div className="stack">
              <div>
                <h3>{t("邮件与单证", "Emails & documents")}</h3>
                <p className="hint">
                  {t(
                    "支持导入文件或粘贴原文。草稿需自行核对并发送。",
                    "Import files or paste source text. Review and send drafts yourself.",
                  )}
                </p>
              </div>
              <div>
                <h3>{t("订舱、放行与跟踪", "Booking, clearance & tracking")}</h3>
                <p className="hint">
                  {t(
                    "依据承运人或代理反馈登记实际节点。地图反映计划航线。",
                    "Record events from carrier or agent feedback. Maps show planned routes.",
                  )}
                </p>
              </div>
              <div>
                <h3>{t("费用与结算", "Billing")}</h3>
                <p className="hint">
                  {t(
                    "在系统登记账单与核销流水。资金划转通过原有银行渠道完成。",
                    "Record invoices and settlements here. Transfer funds via your bank.",
                  )}
                </p>
              </div>
            </div>
          </Card>
        </div>
        <OfficePanel />
        <Card
          title={
            <>
              <Users size={17} />
              {t("团队成员", "Members")} · {members.length}
            </>
          }
          actions={
            <>
              {leads.includes(ws.role) && (
                <Link className="btn" to="/duties">
                  {t("岗位交接", "Responsibility handover")}
                </Link>
              )}
              {admin && (
                <button className="btn primary" onClick={() => set("invite")}>
                  <UserPlus size={16} />
                  {t("邀请成员", "Invite member")}
                </button>
              )}
            </>
          }
          flush
        >
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("姓名", "Name")}</th>
                  <th>{t("用户名", "Username")}</th>
                  <th>{t("岗位", "Role")}</th>
                  <th>{t("状态", "Status")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {members.map((m) => (
                  <tr key={m.id}>
                    <td>
                      {m.name}
                      {m.user === user.id && <small> · {t("我", "Me")}</small>}
                    </td>
                    <td>@{m.username}</td>
                    <td>{t(...roles[m.role])}</td>
                    <td>
                      <Status value={m.active ? "active" : "off"} />
                    </td>
                    <td>
                      <div className="actions">
                        {leads.includes(ws.role) && (
                          <Link className="btn tiny" to={"/duties/" + m.id}>
                            {t("交接", "Handover")}
                          </Link>
                        )}
                        {admin && m.user !== user.id && (
                          <button className="btn tiny" onClick={() => set(m)}>
                            <Settings2 size={14} />
                            {t("调整权限", "Edit permissions")}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        {admin &&
          (!invites.data ? (
            <Load {...invites} />
          ) : invites.data.length > 0 ? (
            <Card title={t("生效中的邀请", "Pending invitations")} flush>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>{t("岗位", "Role")}</th>
                      <th>{t("过期时间", "Expires")}</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {invites.data.map((i) => (
                      <tr key={i.id}>
                        <td>{t(...roles[i.role])}</td>
                        <td>{timestamp(i.expires_at)}</td>
                        <td>
                          <button
                            className="btn tiny negative"
                            onClick={() =>
                              run({
                                title: t("撤销邀请", "Revoke invitation"),
                                path: "team",
                                values: { action: "revoke", id: i.id },
                                danger: true,
                                body: (
                                  <p>
                                    {t(...roles[i.role])} · {timestamp(i.expires_at)}
                                  </p>
                                ),
                              })
                            }
                          >
                            {t("撤销", "Revoke")}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : null)}
      </div>
      {modal === "password" ? (
        <Password close={close} />
      ) : (
        modal && <TeamForm close={close} member={modal === "invite" ? undefined : modal} />
      )}
      {action && <ActionForm action={action} close={() => run(undefined)} />}
    </>
  )
}
