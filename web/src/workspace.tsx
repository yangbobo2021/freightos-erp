// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type ReactElement, lazy, Suspense, useLayoutEffect, useRef } from "react"
import { commercial, staff, setOfficeZone, setCurrencyPlaces } from "./labels"
import { startTransition, useState, useCallback, useEffect } from "react"
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom"
import {
  ArrowLeftRight,
  Bell,
  BookOpenCheck,
  Boxes,
  Building2,
  Check,
  ChevronDown,
  ChevronsUpDown,
  CircleAlert,
  CalendarClock,
  ClipboardList,
  Container,
  PanelsTopLeft,
  FileCheck2,
  FileSpreadsheet,
  Globe2,
  Inbox,
  MessagesSquare,
  LayoutDashboard,
  LogOut,
  Map,
  Menu,
  Network,
  LayoutGrid,
  Plane,
  PanelLeft,
  ReceiptText,
  Files,
  Search,
  Settings2,
  Ship,
  Sparkles,
  Users,
  UserRoundCheck,
  Workflow,
  Target,
  X,
  ChartNoAxesCombined,
  type LucideIcon,
} from "lucide-react"
import {
  AppState,
  useLang,
  useResource,
  type Client,
  type FormRequest,
  type MenuRequest,
  type Notice,
} from "./api"
import type { Session, Workspace, Overview, Ports, Member } from "./types"
import { roles, type T } from "./labels"
import { Brand, Load } from "./ui"
import { DeskProvider } from "./companion/view"
import { sectionOf, useRail } from "./rail"
import { Finder } from "./finder"
import { Dashboard, Analytics, NetworkPage } from "./overview"
import { Collection } from "./collection"
import { Editor } from "./editor"
import "./detail.css"
import "./workspace.css"

import Studio from "./studio"
import { Decisions } from "./agenda"
const Assistant = lazy(() => import("./assistant").then((m) => ({ default: m.Assistant })))
const Details = lazy(() => import("./detail").then((m) => ({ default: m.Details })))
const Opening = lazy(() => import("./opening"))
const Retention = lazy(() => import("./retention"))
const Settings = lazy(() => import("./settings").then((m) => ({ default: m.Settings })))
const Remittances = lazy(() => import("./ledger").then((m) => ({ default: m.Remittances })))
const RemittanceView = lazy(() => import("./ledger").then((m) => ({ default: m.RemittanceView })))
const Aging = lazy(() => import("./ledger").then((m) => ({ default: m.Aging })))
const Enquiries = lazy(() => import("./rfq"))
const Pipeline = lazy(() => import("./sales"))
const Catalogue = lazy(() => import("./directory/catalogue"))
const AccessGrants = lazy(() => import("./client/grants"))
const People = lazy(() => import("./teamwork/people"))
const Duties = lazy(() => import("./duties"))
const Responsibilities = lazy(() => import("./ownership"))
const Teamwork = lazy(() => import("./teamwork"))
const Performance = lazy(() => import("./metrics"))
const Explore = lazy(() => import("./explore"))
const Quality = lazy(() => import("./quality"))
const BranchComparison = lazy(() => import("./metrics/branches"))
const LinkedReport = lazy(() => import("./metrics/linked"))
const CashFlow = lazy(() => import("./cashflow"))
const ReceiptDesk = lazy(() => import("./receipts"))
const Collections = lazy(() => import("./collections"))
const Credit = lazy(() => import("./credit"))
const Statements = lazy(() => import("./statements"))
const Journal = lazy(() => import("./journal"))
const Funds = lazy(() => import("./funds"))
const Accruals = lazy(() => import("./billing/accruals"))
const Payables = lazy(() => import("./payables"))
const Billing = lazy(() => import("./billing"))
const BillRuns = lazy(() => import("./billruns"))
const Handover = lazy(() => import("./handover"))
const Work = lazy(() => import("./work"))
const BriefView = lazy(() => import("./brief"))
const CarrierNotices = lazy(() => import("./carrier"))
const BookingReview = lazy(() => import("./metrics/booking"))
const AirCharges = lazy(() => import("./aircharges"))
const Capacity = lazy(() => import("./capacity"))
const AirRecovery = lazy(() => import("./airrecovery"))
type Navigation = [string, LucideIcon, [string, string], number?]
const icons: Record<string, LucideIcon> = {
  home: LayoutDashboard,
  studio: Sparkles,
  rfqs: MessagesSquare,
  inbox: Inbox,
  decisions: CircleAlert,
  responsibilities: UserRoundCheck,
  explore: PanelsTopLeft,
  bills: Files,
  analytics: ChartNoAxesCombined,
  performance: ChartNoAxesCombined,
  work: LayoutGrid,
  "work.air-files": Plane,
  shipments: Ship,
  consols: Boxes,
  "carrier-notices": CalendarClock,
  handover: ArrowLeftRight,
  containers: Container,
  documents: FileCheck2,
  map: Map,
  customers: Users,
  pipeline: Target,
  rates: BookOpenCheck,
  quotes: FileSpreadsheet,
  charges: ReceiptText,
  tasks: ClipboardList,
  rules: Workflow,
  audit: Network,
}

function navigation(
  t: T,
  info: Overview | undefined,
  workspace: Workspace,
  billing: boolean,
): [string, Navigation[]][] {
  const names = {
    main: "",
    operations: t("业务管理", "Operations"),
    commercial: billing ? t("销售与财务", "Commercial") : t("客户资料", "Customers"),
    team: t("团队协作", "Team"),
  }
  const sections: Record<string, Navigation[]> = {}
  for (const entry of workspace.navigation.rail) {
    const items = (sections[entry.group] ??= [])
    items.push([
      entry.path,
      icons[entry.key] || LayoutGrid,
      entry.name,
      entry.count ? info?.[entry.count] : undefined,
    ])
  }
  return Object.entries(sections).map(([group, items]) => [names[group as keyof typeof names], items])
}

function OfficeMenu({
  options,
  active,
  select,
}: {
  options: Workspace[]
  active: number
  select: (id: number) => void
}) {
  const { t } = useLang()
  const [search, setSearch] = useState("")
  const activeButton = useRef<HTMLButtonElement>(null)
  const needle = search.trim().toLowerCase()
  useLayoutEffect(() => {
    if (!needle) activeButton.current?.scrollIntoView({ block: "nearest" })
  }, [active, needle])
  const detail = (w: Workspace) => [w.code, t(...roles[w.role])].filter(Boolean).join(" · ")
  const matches = options.filter((w) =>
    [w.name, w.code].some((value) => value.toLowerCase().includes(needle)),
  )
  return (
    <div className="popover office-options" id="office-options">
      <h4>{t("切换工作空间", "Workspaces")}</h4>
      {options.length > 5 && (
        <input
          type="search"
          value={search}
          aria-label={t("搜索机构名称或代码", "Search by office name or code")}
          placeholder={t("机构名称或代码", "Office name or code")}
          onChange={(event) => setSearch(event.currentTarget.value)}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown" && matches.length) {
              event.preventDefault()
              event.currentTarget.nextElementSibling?.querySelector("button")?.focus()
            }
          }}
        />
      )}
      <div className="office-list">
        {matches.map((w) => (
          <button
            key={w.id}
            aria-label={w.name}
            aria-description={detail(w)}
            ref={w.id === active ? activeButton : undefined}
            aria-current={w.id === active ? "true" : undefined}
            onClick={() => select(w.id)}
          >
            <Building2 size={16} />
            <span>
              {w.name}
              <small>{detail(w)}</small>
            </span>
            {w.id === active && <Check size={16} />}
          </button>
        ))}
        {!matches.length && <p role="status">{t("未找到匹配的机构", "No matching offices")}</p>}
      </div>
    </div>
  )
}

interface Props {
  session: Session
  api: Client
  workspace: Workspace
  choose: (id: number) => void
  logout: () => Promise<void>
  reloadSession: () => void
}
export function WorkspaceApp({ session, api, workspace, choose, logout, reloadSession }: Props) {
  const { t, lang, toggle } = useLang()
  const [revision, bump] = useState(0)
  const refresh = useCallback(() => bump((n) => n + 1), [])
  const [fold, setFold] = useState(localStorage.getItem("pf-fold") === "1")
  const [mobile, setMobile] = useState(false)
  const [search, setSearch] = useState(false)
  const [menu, setMenu] = useState<"profile" | "spaces" | null>(null)
  const [editor, open] = useState<FormRequest>()
  const [assistant, setAssistant] = useState<MenuRequest>()
  const [hidden, collapse] = useState(false)
  const [panel, resetPanel] = useState(0)
  const ask = (item?: MenuRequest) => {
    if (item || !assistant) {
      setAssistant(item || {})
      resetPanel((n) => n + 1)
    }
    collapse(false)
  }
  const [toast, setToast] = useState<Notice>()
  const notice = useCallback((text: string, error = false) => setToast({ text, error }), [])
  setOfficeZone(workspace.time_zone)
  const handler = workspace.role === "handler"
  const driver = workspace.role === "driver"
  const gate = workspace.role === "gate"
  const personnel = workspace.role === "hr"
  const limited = personnel || workspace.role === "counter" || handler || driver || gate
  const geography = useResource<import("./types").Geography>(api, limited ? null : "geography")
  setCurrencyPlaces(geography.data?.currencies)
  const ports = useResource<Ports>(api, limited ? null : "ports", revision)
  const members = useResource<Member[]>(api, limited ? null : "team", revision)
  const info = useResource<Overview>(api, limited ? null : "overview", revision)
  const navigate = useNavigate()
  const { pathname, search: locationQuery } = useLocation()
  const user = session.user!
  const billing = commercial.includes(workspace.role)
  const reporting =
    staff.includes(workspace.role) || workspace.role === "viewer" || workspace.role === "auditor"
  const groups = navigation(t, info.data, workspace, billing)
  const accessible = workspace.navigation.collections
  const section = sectionOf(pathname, workspace.navigation.sections)
  const rail = useRail(pathname + lang + fold, mobile, setMobile)
  const current = groups.flatMap((g) => g[1]).find(([path]) => path === section)
  const title = personnel
    ? t("团队名录", "Team directory")
    : gate
      ? t("场站门岗", "Gate desk")
      : driver
        ? t("司机作业", "Driver")
        : handler
          ? t("搬运作业", "Material handling")
          : limited
            ? t("盘点作业", "Counting")
            : current
              ? t(...current[2])
              : t("空间设置", "Settings")
  useLayoutEffect(() => {
    setMobile(false)
    setMenu(null)
    setSearch(false)
    window.scrollTo(0, 0)
    document.title = title + " · Portfold"
  }, [pathname, title])
  useEffect(() => {
    if (toast) {
      const timer = setTimeout(() => setToast(undefined), toast.error ? 6500 : 3000)
      return () => clearTimeout(timer)
    }
  }, [toast])
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (
        (e.metaKey || e.ctrlKey) &&
        e.key.toLowerCase() === "k" &&
        !document.querySelector("dialog[open]:not(.assistant)")
      ) {
        e.preventDefault()
        setMobile(false)
        setSearch(true)
      }
      if (e.key === "Escape") {
        setMenu(null)
        setMobile(false)
      }
    }
    const foreground = () => {
      // The root already rechecks the session on resume.
      if (!document.hidden) refresh()
    }
    window.addEventListener("keydown", key)
    document.addEventListener("visibilitychange", foreground)
    return () => {
      window.removeEventListener("keydown", key)
      document.removeEventListener("visibilitychange", foreground)
    }
  }, [refresh])
  const failure = members.error || info.error || ports.error
  const onLogout = () => logout().catch((e) => notice(e.message, true))
  const renderers: Record<string, ReactElement> = {
    home: <Dashboard />,
    rfqs: <Enquiries key={pathname} />,
    studio: <Studio />,
    "carrier-notices": <CarrierNotices key={pathname} />,
    "air-charges": <AirCharges key={pathname} />,
    capacity: <Capacity key={locationQuery} />,
    "flight-recovery": <AirRecovery key={pathname} />,
    brief: <BriefView />,
    work: <Work />,
    decisions: <Decisions />,
    responsibilities: <Responsibilities key={pathname} />,
    explore: <Explore />,
    quality: <Quality />,
    pipeline: <Pipeline key={pathname} />,
    directory: <Catalogue key={pathname} />,
    "client-access": <AccessGrants key={pathname} />,
    duties: <Duties />,
    teamwork: <Teamwork />,
    handover: <Handover key={pathname} />,
    map: <NetworkPage />,
    payables: <Payables />,
    funds: <Funds />,
    periods: <Journal />,
    statements: <Statements />,
    credit: <Credit />,
    receipts: <ReceiptDesk />,
    collections: <Collections />,
    cashflow: <CashFlow />,
    "booking-review": <BookingReview key={pathname} />,
    analytics: <Performance />,
    branches: <BranchComparison choose={choose} />,
    office: <LinkedReport />,
    summary: <Analytics />,
    accruals: <Accruals />,
    aging: <Aging />,
    "bill-runs": <BillRuns />,
    bills: <Billing />,
    remittances: <Remittances />,
    "remittance-detail": <RemittanceView />,
    "opening-shipments": <Opening key="shipments" kind="shipments" />,
    "opening-balances": <Opening key="balances" kind="balances" />,
    retention: <Retention />,
    settings: <Settings />,
    performance: billing ? (
      <Navigate to={"/analytics" + window.location.search} replace />
    ) : (
      <Performance />
    ),
  }
  return (
    <AppState.Provider
      value={{
        workspace,
        session,
        user,
        api,
        revision,
        refresh,
        notice,
        open,
        ask,
        members: members.data || [],
        geography: geography.data,
        ports: ports.data || {},
        overview: info.data,
        reloadSession,
      }}
    >
      {limited ? (
        <div className="station-view">
          <header className="topbar">
            <Brand />
            <select
              aria-label={t("切换工作空间", "Workspaces")}
              value={workspace.id}
              onChange={(e) => {
                navigate("/")
                choose(Number(e.target.value))
              }}
            >
              {session.workspaces?.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
            <button type="button" className="btn" onClick={toggle}>
              {lang === "zh" ? "EN" : "中文"}
            </button>
            <button type="button" className="icon" aria-label={t("退出", "Log out")} onClick={onLogout}>
              <LogOut size={18} />
            </button>
          </header>
          <main className="content">
            <Suspense fallback={<Load />}>
              <Routes>
                {personnel ? (
                  <>
                    <Route path="/people" element={<People />} />
                    <Route path="*" element={<Navigate to="/people" replace />} />
                  </>
                ) : (
                  <>
                    <Route path="/work/:slug/:id?" element={<Work />} />
                    <Route
                      path="*"
                      element={
                        <Navigate
                          replace
                          to={
                            gate
                              ? "/work/yards"
                              : driver
                                ? "/work/driver-duties"
                                : handler
                                  ? "/work/handling-jobs"
                                  : "/work/stock-counts"
                          }
                        />
                      }
                    />
                  </>
                )}
              </Routes>
            </Suspense>
          </main>
          {toast && (
            <div className={"toast " + (toast.error ? "bad" : "")} role="status">
              {toast.text}
            </div>
          )}
        </div>
      ) : (
        <DeskProvider
          navigation={workspace.navigation}
          active={!!assistant && !hidden}
          className={"shell " + (fold ? "fold " : "") + (mobile ? "mobile-open" : "")}
        >
          {mobile && (
            <button
              aria-hidden="true"
              tabIndex={-1}
              className="scrim mobile-only"
              onClick={() => setMobile(false)}
            />
          )}
          <aside
            id="workspace-rail"
            className="rail"
            ref={rail.panel}
            onKeyDown={rail.contain}
            aria-label={t("工作区导航", "Workspace navigation")}
            role={mobile ? "dialog" : undefined}
            aria-modal={mobile || undefined}
          >
            <div className="rail-head">
              <Link className="brand-link" to="/" aria-label="Portfold" onClick={() => setMobile(false)}>
                <Brand />
              </Link>
              <button
                className="icon mobile-only"
                onClick={() => setMobile(false)}
                aria-label={t("关闭菜单", "Close menu")}
              >
                <X />
              </button>
            </div>
            <nav>
              {groups.map(([label, items]) => (
                <div className="nav-set" key={label}>
                  {label && <div className="group-label">{label}</div>}
                  {items.map(([path, Icon, text, count]) => (
                    <Link
                      title={t(...text)}
                      key={path}
                      to={path}
                      className={path === section ? "active" : undefined}
                      aria-current={path === section ? "page" : undefined}
                      onClick={() => setMobile(false)}
                    >
                      <Icon size={18} />
                      <span>{t(...text)}</span>
                      {!!count && <b className={path === "/decisions" ? "hot" : ""}>{count}</b>}
                    </Link>
                  ))}
                </div>
              ))}
            </nav>
            <div className="rail-bottom">
              <NavLink to="/settings" title={t("空间设置", "Settings")} onClick={() => setMobile(false)}>
                <Settings2 size={18} />
                <span>{t("空间设置", "Settings")}</span>
              </NavLink>
            </div>
          </aside>
          <div className="surface" inert={mobile}>
            <header className="topbar">
              <button
                aria-label={t("折叠导航", "Toggle sidebar")}
                className="icon desktop-only"
                onClick={() => {
                  setFold(!fold)
                  localStorage.setItem("pf-fold", fold ? "0" : "1")
                }}
              >
                <PanelLeft />
              </button>
              <button
                ref={rail.trigger}
                aria-controls="workspace-rail"
                aria-expanded={mobile}
                aria-label={t("打开菜单", "Menu")}
                className="icon mobile-only"
                onClick={() => setMobile(true)}
              >
                <Menu />
              </button>
              <span className="divider" />
              <div
                className="relative space-select"
                onKeyDown={(event) => {
                  if (event.key === "Escape" && menu === "spaces") {
                    event.preventDefault()
                    event.stopPropagation()
                    setMenu(null)
                    event.currentTarget.querySelector("button")?.focus()
                  }
                }}
              >
                <button
                  className="plain workspace-button"
                  aria-expanded={menu === "spaces"}
                  aria-controls={menu === "spaces" ? "office-options" : undefined}
                  onClick={() => setMenu(menu === "spaces" ? null : "spaces")}
                >
                  <Building2 size={17} />
                  <span>{workspace.name}</span>
                  <ChevronsUpDown size={14} />
                </button>
                {menu === "spaces" && (
                  <OfficeMenu
                    options={session.workspaces ?? []}
                    active={workspace.id}
                    select={(id) => {
                      setMenu(null)
                      startTransition(() => {
                        navigate("/")
                        choose(id)
                      })
                    }}
                  />
                )}
              </div>
              <div className="right-tools">
                <button
                  className="search-trigger"
                  onClick={() => setSearch(true)}
                  aria-label={t("全局搜索", "Search")}
                >
                  <Search size={16} />
                  <span>{t("搜索单号、客户、功能", "Search or go to")}</span>
                  <kbd>⌘ K</kbd>
                </button>
                {reporting && (
                  <button
                    className="icon assistant-trigger"
                    title={t("打开助手", "Assistant")}
                    type="button"
                    aria-label={
                      pathname === "/" ? t("打开助手", "Open assistant") : t("打开助手", "Assistant")
                    }
                    onClick={() => ask()}
                  >
                    <Sparkles size={19} />
                  </button>
                )}
                <button className="icon lang" title={t("English", "简体中文")} onClick={toggle}>
                  <Globe2 />
                  <span>{lang === "zh" ? "EN" : "中"}</span>
                </button>
                <Link to="/decisions" className="icon notify" aria-label={t("通知", "Notifications")}>
                  <Bell />
                  {!!info.data?.urgent && <i />}
                </Link>
                <span className="divider" />
                <div className="relative">
                  <button
                    className="profile"
                    onClick={() => setMenu(menu === "profile" ? null : "profile")}
                    aria-label={t("个人菜单", "Account")}
                  >
                    <span className="avatar">{user.name.slice(0, 1).toUpperCase()}</span>
                    <ChevronDown size={14} />
                  </button>
                  {menu === "profile" && (
                    <div className="popover right">
                      <h4>
                        {user.name} · {t(...roles[workspace.role])}
                      </h4>
                      <Link to="/settings" onClick={() => setMenu(null)}>
                        <Settings2 />
                        {t("账号与团队", "Account and team")}
                      </Link>
                      <button
                        onClick={() => {
                          setMenu(null)
                          toggle()
                        }}
                      >
                        <Globe2 />
                        {lang === "zh" ? "English" : "简体中文"}
                      </button>
                      {!!session.portals?.length && (
                        <a href="/client/">
                          <Globe2 />
                          {t("客户门户", "Client portal")}
                        </a>
                      )}
                      <button onClick={onLogout}>
                        <LogOut />
                        {t("退出登录", "Sign out")}
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </header>
            {menu && (
              <button
                aria-label={t("收起", "Dismiss")}
                className="menu-dismiss"
                onClick={() => setMenu(null)}
              />
            )}
            <main className="content">
              {failure && (
                <button
                  className="inline-error"
                  onClick={() => {
                    info.retry()
                    members.retry()
                    ports.retry()
                  }}
                >
                  {failure} · {t("点击重试", "Retry")}
                </button>
              )}
              {/* Commit the new path and its loading state together. A late page
                  must not dismiss a picker opened after the address changed. */}
              <Suspense key={pathname} fallback={<Load />}>
                <Routes>
                  {workspace.navigation.panels.map(({ id, pattern }) => (
                    <Route key={id} path={pattern} element={renderers[id]} />
                  ))}
                  {accessible.map((kind) => (
                    <Route
                      key={kind}
                      path={"/" + kind}
                      element={<Collection key={kind} kind={kind} />}
                    />
                  ))}
                  {accessible.map((kind) => (
                    <Route
                      key={kind}
                      path={"/" + kind + "/:id"}
                      element={<Details key={pathname} kind={kind} />}
                    />
                  ))}
                  <Route path="*" element={<Navigate to="/" replace />} />
                </Routes>
              </Suspense>
            </main>
          </div>
          {search && <Finder close={() => setSearch(false)} />}
          {editor && (
            <Editor
              key={editor.kind + "-" + (editor.edit?.id || "new")}
              request={editor}
              close={() => open(undefined)}
            />
          )}
          {assistant && (
            <Suspense
              fallback={
                <aside className="pf-side">
                  <Load />
                </aside>
              }
            >
              <Assistant
                key={panel}
                context={assistant}
                hidden={hidden}
                collapse={() => collapse(true)}
                close={() => setAssistant(undefined)}
              />
            </Suspense>
          )}
          {toast && (
            <div className={"toast " + (toast.error ? "bad" : "")} role="status">
              {toast.error ? <CircleAlert size={17} /> : <Check size={17} />}
              <span>{toast.text}</span>
              <button
                className="plain"
                aria-label={t("关闭", "Dismiss")}
                onClick={() => setToast(undefined)}
              >
                <X size={16} />
              </button>
            </div>
          )}
        </DeskProvider>
      )}
    </AppState.Provider>
  )
}
