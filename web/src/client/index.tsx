// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useEffect, useMemo, useCallback } from "react"
import { Navigate, NavLink, Route, Routes, useNavigate } from "react-router-dom"
import { ArrowLeft, Check, Clock3, Globe2, LogOut, RefreshCw, ShieldCheck } from "lucide-react"
import { Brand, Load, Flag, Modal, FormFooter, useSubmit } from "../ui"
import { createClient, useLang, type Client } from "../api"
import { setOfficeZone } from "../labels"
import type { Session } from "../types"
import { type CustomerGrant, range, labels, explain } from "./scope"
import { PortalContext, type Environment, useClientData, usePortal } from "./runtime"
import "./portal.css"
import { Inquiries, InquiryDetail } from "./inquiries"
import { Bookings, BookingDetail } from "./bookings"
import { ClientQuotes, ClientQuoteDetail } from "./quotes"
import { Prices, PriceDetail } from "./prices"
import { Packing, PackDetail } from "./packing"
import { Services, ServiceDetail } from "./services"
import { Papers, PaperDetail } from "./papers"
import { Shipments, Shipment } from "./track"
import { ClientReceipts, ClientReceipt } from "./receipts"
import { ClientStatements, ClientStatement } from "./statements"
import { ClientBills, InvoiceDetail } from "./invoices"
import { Notices, NoticeDetail } from "./mailbox"
import { type Permission } from "./scope"

const modules: {
  to: string
  permission: Permission
  label: [string, string]
  main: React.ComponentType
  detail?: React.ComponentType
}[] = [
  {
    to: "inquiries",
    permission: "quotes",
    label: ["我的询价", "My enquiries"],
    main: Inquiries,
    detail: InquiryDetail,
  },
  {
    to: "quotes",
    permission: "quotes",
    label: ["我的报价", "My quotes"],
    main: ClientQuotes,
    detail: ClientQuoteDetail,
  },
  {
    to: "prices",
    permission: "quotes",
    label: ["专属价", "My rates"],
    main: Prices,
    detail: PriceDetail,
  },
  {
    to: "bookings",
    permission: "booking",
    label: ["我的订舱", "My bookings"],
    main: Bookings,
    detail: BookingDetail,
  },
  { to: "jobs", permission: "track", label: labels.track, main: Shipments, detail: Shipment },
  {
    to: "notices",
    permission: "track",
    label: ["通知与交单", "Notices & files"],
    main: Notices,
    detail: NoticeDetail,
  },
  { to: "packing", permission: "packing", label: labels.packing, main: Packing, detail: PackDetail },
  {
    to: "papers",
    permission: "documents",
    label: ["提交与补件", "Submissions"],
    main: Papers,
    detail: PaperDetail,
  },
  {
    to: "services",
    permission: "service",
    label: labels.service,
    main: Services,
    detail: ServiceDetail,
  },
  {
    to: "bills",
    permission: "billing",
    label: ["运费账单", "Freight bills"],
    main: ClientBills,
    detail: InvoiceDetail,
  },
  {
    to: "statements",
    permission: "billing",
    label: ["期间对账", "Statements"],
    main: ClientStatements,
    detail: ClientStatement,
  },
  {
    to: "receipts",
    permission: "remit",
    label: ["付款通知", "Payment notices"],
    main: ClientReceipts,
    detail: ClientReceipt,
  },
]

type Props = { session: Session; logout: () => Promise<void>; reload: () => void }

function Profile() {
  const { t } = useLang()
  const { grant } = usePortal()
  const { data, error, retry } = useClientData<CustomerGrant>("")
  if (!data) return <Load error={error} retry={retry} />
  return (
    <section className="portal-page">
      <div className="portal-heading">
        <div>
          <small>{grant.office}</small>
          <h1>{t("客户授权", "Client access")}</h1>
        </div>
        <span className="portal-ok">
          <ShieldCheck size={16} />
          {t("身份已核实", "Verified")}
        </span>
      </div>
      <div className="portal-sheet">
        <div className="portal-line">
          <div>
            <h2>{grant.customer}</h2>
            <p>
              {grant.contact} · {range(t, grant.scope)}
            </p>
          </div>
          <span>
            {t("有效至", "Valid through")} {grant.until}
          </span>
        </div>
        {grant.permissions.map((p) => (
          <div className="portal-line" key={p}>
            <b>
              <Check size={16} />
              {t(...labels[p])}
            </b>
            <span>{t(...explain[p])}</span>
          </div>
        ))}
      </div>
      <p className="hint">
        {t("如需增减权限，请联系货代核实。", "Contact your forwarding team to change your access.")}
      </p>
    </section>
  )
}
function Password({ client, close, reload }: { client: Client; close: () => void; reload: () => void }) {
  const { t } = useLang()
  const { run, busy, error } = useSubmit(async (form) => {
    await client("session", {
      data: { action: "password", old: form.get("old"), password: form.get("password") },
    })
    reload()
    close()
  })
  return (
    <Modal title={t("修改密码", "Change password")} close={close} locked={busy}>
      <form onSubmit={run}>
        <div className="modal-body stack">
          <label>
            {t("原密码", "Current password")}
            <input type="password" name="old" autoComplete="current-password" required />
          </label>
          <label>
            {t("新密码", "New password")}
            <input
              type="password"
              name="password"
              minLength={10}
              maxLength={256}
              autoComplete="new-password"
              required
            />
          </label>
        </div>
        <FormFooter close={close} busy={busy} error={error} />
      </form>
    </Modal>
  )
}

function Active({
  session,
  logout,
  reload,
  grant,
  choose,
}: Props & { grant: CustomerGrant; choose: (id: number) => void }) {
  const { t, lang, toggle } = useLang()
  const [password, show] = useState(false)
  const [revision, setRevision] = useState(0),
    [message, notice] = useState("")
  const { id, version } = grant
  const api = useMemo(
    () => createClient(lang, session.csrf, undefined, { id, version }),
    [lang, session.csrf, id, version],
  )
  const refresh = useCallback(() => setRevision((v) => v + 1), [])
  const menu = modules.filter((v) => grant.permissions.includes(v.permission))
  const home = "/client/" + (menu[0]?.to || "access")
  const context: Environment = { grant, api, revision, refresh, notice }
  useEffect(() => {
    if (!message) return
    const h = window.setTimeout(() => notice(""), 5200)
    return () => clearTimeout(h)
  }, [message])
  return (
    <PortalContext.Provider value={context}>
      <div className="portal-shell">
        <header className="portal-top">
          <div className="portal-container">
            <div className="portal-mark">
              <Brand />
              <span>{t("客户门户", "Client portal")}</span>
            </div>
            <div className="portal-identity">
              {session.portals!.length > 1 ? (
                <select
                  aria-label={t("切换客户授权", "Switch account")}
                  value={id}
                  onChange={(e) => choose(Number(e.target.value))}
                >
                  {session.portals!.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.customer} · {r.office}
                    </option>
                  ))}
                </select>
              ) : (
                <div>
                  <strong>{grant.customer}</strong>
                  <small>{grant.office}</small>
                </div>
              )}
              <button className="plain" onClick={toggle} title={t("切换语言", "Language")}>
                <Globe2 size={16} />
                {lang === "zh" ? "EN" : "中文"}
              </button>
              <button
                className="plain"
                onClick={() => logout().catch((e) => notice(e.message))}
                aria-label={t("退出登录", "Sign out")}
              >
                <LogOut size={18} />
              </button>
            </div>
          </div>
        </header>
        {grant.training && (
          <div className="portal-training">
            {t("培训空间 · 仅限虚构业务", "Training · Fictional records only")}
          </div>
        )}
        {grant.state === "pending" ? (
          <div className="portal-wait">
            <Clock3 size={32} />
            <h1>{t("等待货代核实身份", "Awaiting identity check")}</h1>
            <p>
              {t(
                "已认领邀请。货代核实联系人和授权范围后，业务资料会在这里显示。",
                "Invitation claimed. Your records will appear after your forwarder verifies your identity and access.",
              )}
            </p>
            <button className="btn" onClick={reload}>
              <RefreshCw size={15} />
              {t("刷新授权", "Refresh access")}
            </button>
          </div>
        ) : (
          <div className="portal-container">
            <nav className="portal-nav" aria-label={t("客户功能", "Client tools")}>
              {menu.map((v) => (
                <NavLink key={v.to} to={"/client/" + v.to}>
                  {t(...v.label)}
                </NavLink>
              ))}
              <NavLink end to="/client/access">
                {t("我的授权", "Access")}
              </NavLink>
            </nav>
            <main>
              <Routes>
                {menu.map(({ to, main: Page }) => (
                  <Route key={to} path={"/client/" + to} element={<Page />} />
                ))}
                {menu.map(
                  ({ to, detail: Page }) =>
                    Page && (
                      <Route key={to + "/detail"} path={"/client/" + to + "/:id"} element={<Page />} />
                    ),
                )}
                <Route path="/client/access" element={<Profile />} />
                <Route path="*" element={<Navigate to={home} replace />} />
              </Routes>
            </main>
          </div>
        )}
        <footer className="portal-container portal-foot">
          <span>
            {session.user?.name} · {session.user?.username}
          </span>
          <div className="actions">
            {!!session.workspaces?.length && (
              <a className="link" href="/">
                <ArrowLeft size={14} />
                {t("员工工作台", "Staff workspace")}
              </a>
            )}
            <button className="plain" onClick={() => show(true)}>
              {t("修改密码", "Change password")}
            </button>
          </div>
        </footer>
        {password && <Password client={api} close={() => show(false)} reload={reload} />}
        {message && (
          <div className="portal-toast" role="status">
            {message}
          </div>
        )}
      </div>
    </PortalContext.Provider>
  )
}

export default function Portal(props: Props) {
  const { t } = useLang()
  const { session, logout, reload } = props
  const navigate = useNavigate()
  const [choice, select] = useState(() => Number(localStorage.getItem("pf-portal")))
  const grants = session.portals || []
  const grant =
    grants.find((r) => r.id === choice) || grants.find((r) => r.state === "active") || grants[0]
  useEffect(() => {
    const timer = window.setInterval(
      () => {
        if (document.visibilityState === "visible") reload()
      },
      grant?.state === "pending" ? 15000 : 60000,
    )
    return () => clearInterval(timer)
  }, [reload, grant?.state])
  if (!grant)
    return (
      <div className="portal-wait">
        <Brand />
        <Flag>
          {t(
            "当前账号没有可用的客户授权，请与货代核实。",
            "No active client access. Please contact your forwarder.",
          )}
        </Flag>
        <button className="btn" onClick={reload}>
          {t("刷新授权", "Refresh access")}
        </button>
        {!!session.workspaces?.length && (
          <a href="/" className="link">
            {t("员工工作台", "Staff workspace")}
          </a>
        )}
        <button className="btn" onClick={logout}>
          {t("退出登录", "Sign out")}
        </button>
      </div>
    )
  setOfficeZone(grant.zone)
  function choose(id: number) {
    localStorage.setItem("pf-portal", String(id))
    select(id)
    navigate("/client/", { replace: true })
  }
  return (
    <Active
      {...props}
      key={grant.id + "-" + grant.version + "-" + session.user!.id}
      grant={grant}
      choose={choose}
    />
  )
}
