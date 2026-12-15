// SPDX-FileCopyrightText: 2026 yangbobo2021
import "./base.css"
import { createRoot } from "react-dom/client"
import {
  lazy,
  Suspense,
  useState,
  useEffect,
  useCallback,
  useRef,
  useMemo,
  Component,
  type ReactNode,
} from "react"
import { BrowserRouter } from "react-router-dom"
import { ArrowRight, Eye, EyeOff, Globe2, LockKeyhole, FlaskConical } from "lucide-react"
import { Locale, useLang, createClient, type Client } from "./api"
import { Brand, Flag, Spinner, Load, useSubmit } from "./ui"
import { WorkspaceApp } from "./workspace"
import type { Session } from "./types"
import { useLanguage } from "./language"
import cover from "./passage.png"

export function Language() {
  const { lang, toggle } = useLang()
  return (
    <button className="plain language" type="button" onClick={toggle}>
      <Globe2 size={16} />
      {lang === "zh" ? "English" : "简体中文"}
    </button>
  )
}
function Account({
  session,
  api,
  complete,
  token,
}: {
  session: Session
  api: Client
  complete: (next: Session, ws?: number) => void
  token: string
}) {
  const { t, lang } = useLang()
  const [visible, setVisible] = useState(false)
  const [existing, setExisting] = useState(false)
  const forClient = location.pathname.startsWith("/client/") || location.pathname === "/client"
  const redeem = forClient ? "client_join" : "join"
  const joining = !!token,
    setup = session.setup && !joining
  const register = setup || (joining && !existing && !session.user)
  const [avatar, setAvatar] = useState("")
  const { run, error, busy } = useSubmit(async (form) => {
    const data = Object.fromEntries(form)
    let next = await api<Session>("session", {
      data: {
        ...data,
        action: setup ? "setup" : register || session.user ? redeem : "login",
        training: !!data.training,
        token,
      },
    })
    if (joining && existing && !session.user)
      next = await createClient(lang, next.csrf)<Session>("session", { data: { action: redeem, token } })
    if (joining && invitation() !== token) {
      window.dispatchEvent(new Event("check-session"))
      return
    }
    if (joining) history.replaceState({}, "", forClient ? "/client/" : "/")
    if (forClient && next.joined?.kind === "portal")
      localStorage.setItem("pf-portal", String(next.joined.id))
    const destination = next.joined?.kind === "workspace" ? next.joined.id : undefined
    complete(next, setup ? next.workspaces?.at(-1)?.id : destination)
  })
  return (
    <main className="auth">
      <div className="photo">
        <img src={cover} alt="" />
        <Brand />
        <div className="caption">
          <span>{t("全球物流", "GLOBAL LOGISTICS")}</span>
          <h2>{t("港序", "Portfold")}</h2>
        </div>
      </div>
      <div className="auth-side">
        <div className="auth-bar">
          <Brand />
          <Language />
        </div>
        <form className="account" onSubmit={run}>
          <div className="small-mark">
            <span className="brand-mark">
              <i />
              <i />
              <i />
            </span>
            {t("港序 · 全球物流", "Portfold · Global Logistics")}
          </div>
          <h1>
            {setup
              ? t("创建工作空间", "Create workspace")
              : joining
                ? forClient
                  ? t("开通客户门户", "Join the client portal")
                  : t("加入团队", "Join your team")
                : forClient
                  ? t("登录客户门户", "Client sign in")
                  : t("欢迎回来", "Welcome back")}
          </h1>
          <p>
            {setup
              ? t(
                  "设置首位管理员，管理后续的成员和权限。",
                  "Set up the administrator for your organization.",
                )
              : joining
                ? session.user
                  ? t("以当前账号加入", "Join as") + " " + session.user.username
                  : forClient
                    ? t(
                        "请使用邀请指定的账号。货代核实身份后即可访问授权业务。",
                        "Use the account named on the invitation. Your forwarder will verify access.",
                      )
                    : t("使用一次性邀请加入工作空间。", "Redeem a single-use invitation.")
                : forClient
                  ? t("查询货物、核对单证和账单。", "Track your freight, documents and invoices.")
                  : t("登录你的物流工作空间。", "Sign in to your operations workspace.")}
          </p>
          {setup && (
            <label>
              {t("公司名称", "Company")}
              <input
                required
                name="company"
                maxLength={100}
                placeholder={t("企业或团队全称", "Organization name")}
                autoComplete="organization"
              />
            </label>
          )}
          {register && (
            <label>
              {t("你的姓名", "Full name")}
              <input
                required
                name="name"
                maxLength={70}
                autoComplete="name"
                value={avatar}
                onChange={(e) => setAvatar(e.target.value)}
                placeholder={t("用于业务记录和审批", "Used in business records")}
              />
            </label>
          )}
          {!session.user && (
            <>
              <label>
                {t("用户名", "Username")}
                <input
                  autoComplete="username"
                  required
                  name="username"
                  minLength={3}
                  maxLength={120}
                  pattern="[A-Za-z0-9_@.+\-]{3,120}"
                  placeholder={t("英文字母、数字或邮箱", "Username or email")}
                />
              </label>
              <label>
                {t("密码", "Password")}
                <div className="with-icon">
                  <input
                    autoComplete={register ? "new-password" : "current-password"}
                    type={visible ? "text" : "password"}
                    required
                    name="password"
                    minLength={register ? 10 : 1}
                    maxLength={256}
                    placeholder={
                      register
                        ? t("至少 10 个字符，含非数字", "10+ characters, not all numbers")
                        : t("请输入密码", "Your password")
                    }
                  />
                  <button
                    type="button"
                    className="icon"
                    aria-label={t("切换密码可见性", "Toggle password")}
                    onClick={() => setVisible(!visible)}
                  >
                    {visible ? <EyeOff /> : <Eye />}
                  </button>
                </div>
              </label>
            </>
          )}
          {setup && (
            <label className="check">
              <input name="training" type="checkbox" defaultChecked />
              <span>
                {t("同时创建独立的培训空间", "Add a separate training workspace")}
                <small>
                  {t(
                    session.sandbox
                      ? "含 40 票海空进出口示例，可核对 DDP 空运毛利。新建的试用空间保持空白。"
                      : "内含 34 票示例业务，正式空间保持空白。",
                    session.sandbox
                      ? "40 air and ocean import and export examples, including DDP margins. Your new workspace stays empty."
                      : "34 fictional shipments, separate from your new workspace.",
                  )}
                </small>
              </span>
            </label>
          )}
          {error && <Flag danger>{error}</Flag>}
          <button className="btn primary wide" disabled={busy}>
            {setup
              ? t("创建并进入", "Create and enter")
              : joining
                ? t("接受邀请", "Accept invitation")
                : t("登录", "Sign in")}
            {busy ? <Spinner /> : <ArrowRight size={18} />}
          </button>
          {joining && (
            <div className="actions">
              {!session.user && (
                <button type="button" className="plain accent" onClick={() => setExisting(!existing)}>
                  {existing
                    ? t("创建账号", "Create account")
                    : t("使用已有账号", "Use an existing account")}
                </button>
              )}
              {session.user && (
                <button
                  type="button"
                  className="plain accent"
                  onClick={async () => {
                    await api("session", { data: { action: "logout" } })
                    location.reload()
                  }}
                >
                  {t("换个账号", "Switch account")}
                </button>
              )}
              <a className="muted" href={forClient ? "/client/" : "/"}>
                {t("取消", "Cancel")}
              </a>
            </div>
          )}
          {!register && !joining && (
            <small className="auth-note">
              <LockKeyhole size={14} />
              {t(
                "首次加入，请使用团队管理员的邀请链接。",
                "Use an invitation link to join for the first time.",
              )}
            </small>
          )}
        </form>
      </div>
    </main>
  )
}

const ClientPortal = lazy(() => import("./client"))
function invitation() {
  if (location.pathname === "/") return new URLSearchParams(location.hash.slice(1)).get("invite") || ""
  if (location.pathname === "/client" || location.pathname.startsWith("/client/"))
    return new URLSearchParams(location.hash.slice(1)).get("client") || ""
  return ""
}
function App() {
  const [session, setSession] = useState<Session>()
  const [failure, setFailure] = useState("")
  const [selected, setSelected] = useState(Number(localStorage.getItem("pf-workspace")))
  const [token, setToken] = useState(invitation)
  useEffect(() => {
    const changed = () => setToken(invitation())
    window.addEventListener("hashchange", changed)
    return () => window.removeEventListener("hashchange", changed)
  }, [])
  const workspace = session?.workspaces?.find((w) => w.id === selected) ?? session?.workspaces?.[0]
  const customer =
    location.pathname === "/client" ||
    location.pathname.startsWith("/client/") ||
    (!workspace && !!session?.portals?.length)
  const locale = useLanguage(token ? undefined : session?.user?.id, workspace, customer)
  const { lang } = locale
  const revision = useRef(0)
  // A session response carries a fresh CSRF mask. Only writes need the mask.
  // Remounting WorkspaceApp still clears all reads on membership/version changes.
  const read = useMemo(() => createClient(lang, "", workspace?.id), [lang, workspace?.id])
  const api = useMemo(
    () =>
      Object.assign(
        createClient(lang, session?.csrf || "", workspace?.id, undefined, workspace?.ai_provider),
        { read },
      ),
    [lang, session?.csrf, workspace?.id, workspace?.ai_provider, read],
  )
  const choose = useCallback((id: number) => {
    setSelected(id)
    localStorage.setItem("pf-workspace", String(id))
  }, [])
  const reload = useCallback(() => {
    const current = ++revision.current
    createClient(
      lang,
      "",
    )<Session>("session")
      .then((s) => {
        if (current !== revision.current) return
        setSession(s)
        setFailure("")
      })
      .catch((e) => {
        if (current === revision.current) setFailure(e.message)
      })
  }, [lang])
  useEffect(() => {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en"
    reload()
    window.addEventListener("check-session", reload)
    const resume = () => {
      if (document.visibilityState === "visible") reload()
    }
    document.addEventListener("visibilitychange", resume)
    return () => {
      revision.current++
      window.removeEventListener("check-session", reload)
      document.removeEventListener("visibilitychange", resume)
    }
  }, [lang, reload])
  const logout = async () => {
    const next = await api<Session>("session", { data: { action: "logout" } })
    revision.current++
    setSession(next)
    setToken("")
    history.replaceState({}, "", location.pathname.startsWith("/client/") ? "/client/" : "/")
  }
  return (
    <Locale.Provider value={locale}>
      {session?.sandbox && (
        <div className="sandbox-bar" role="status">
          <FlaskConical size={14} aria-hidden="true" />
          <strong>{locale.t("隔离试用", "Sandbox")}</strong>
          <b title={session.sandbox}>{session.sandbox}</b>
          <span>{locale.t("请只用虚构资料", "Fictional data only")}</span>
        </div>
      )}
      {!session ? (
        <Load error={failure} retry={reload} />
      ) : !session.user || token ? (
        <Account
          key={token}
          session={session}
          api={api}
          token={token}
          complete={(s, id) => {
            revision.current++
            if (id) choose(id)
            setToken("")
            setSession(s)
          }}
        />
      ) : customer ? (
        <Suspense fallback={<Load />}>
          <BrowserRouter>
            <ClientPortal session={session} logout={logout} reload={reload} />
          </BrowserRouter>
        </Suspense>
      ) : workspace ? (
        <BrowserRouter>
          <WorkspaceApp
            key={workspace.id + "-" + session.user.id + "-" + workspace.role + "-" + workspace.version}
            workspace={workspace}
            session={session}
            api={api}
            logout={logout}
            choose={choose}
            reloadSession={reload}
          />
        </BrowserRouter>
      ) : (
        <div className="status-box">
          <p>{locale.t("当前账号暂无可访问的工作空间。", "No active memberships.")}</p>
          <button className="btn" onClick={logout}>
            {locale.t("退出登录", "Sign out")}
          </button>
        </div>
      )}
    </Locale.Provider>
  )
}

class Boundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    return this.state.failed ? (
      <main className="status-box">
        页面加载失败 · Unable to load this view
        <a className="btn" href="/">
          返回工作台 · Home
        </a>
      </main>
    ) : (
      this.props.children
    )
  }
}
const DriverKit = lazy(() => import("./kit"))
createRoot(document.getElementById("root")!).render(
  <Boundary>
    {location.pathname === "/driver-kit/" ? (
      <Suspense fallback={<Load />}>
        <DriverKit />
      </Suspense>
    ) : (
      <App />
    )}
  </Boundary>,
)
