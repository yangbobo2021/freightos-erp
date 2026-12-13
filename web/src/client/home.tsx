// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import {
  ArrowRight,
  CheckCircle2,
  ChevronRight,
  ClipboardCheck,
  FilePlus2,
  PackageSearch,
  Plus,
  RefreshCw,
  WalletCards,
} from "lucide-react"
import { useLang } from "../api"
import { type Vocabulary, nameOf, icons, stageName } from "../movement"
import { count, money, stages } from "../labels"
import { Load } from "../ui"
import { useClientData, usePortal } from "./runtime"
import { type Job } from "./track"
import "./home.css"

type Work = {
  area: string
  view: string
  count: number
  urgent: boolean
  due: string | null
  items: { id: number; reference: string; due: string | null }[]
}
type Overview = {
  today: string
  queue: Work[]
  progress?: { live: number; attention: number; shipments: Job[] }
  balances?: { currency: string; balance: string }[]
  reviewing?: number
}
const actions: Vocabulary = {
  notices: ["核对通知或附件", "Review a notice or its files"],
  papers: ["提交补件", "Supply requested documents"],
  packing: ["完善装箱单", "Complete a packing list"],
  inquiries: ["补充询价信息", "Complete enquiry details"],
  quotes: ["答复报价", "Respond to an offer"],
  bookings: ["更正订舱要求", "Correct booking instructions"],
  services: ["答复服务工单", "Respond to a service request"],
  bills: ["核对并签收账单", "Review an invoice"],
  statements: ["核对期间往来", "Reconcile a statement"],
}
const dates: Vocabulary = {
  notices: ["回复期限", "Reply by"],
  papers: ["交件期限", "Submit by"],
  quotes: ["有效期至", "Valid to"],
  bookings: ["备货日", "Ready on"],
  services: ["约定日期", "Requested by"],
  bills: ["到期日", "Due"],
}
function ActionList({ queue }: { queue: Work[] }) {
  const { t } = useLang()
  const total = queue.reduce((n, r) => n + r.count, 0)
  return (
    <section className="portal-sheet ph-queue">
      <header>
        <h2>
          <ClipboardCheck size={19} />
          {t("待我办理", "My actions")}
        </h2>
        <b>{count(total)}</b>
      </header>
      {!queue.length && (
        <div className="ph-zero">
          <CheckCircle2 size={20} />
          {t("当前没有需要你处理的事项。", "You’re up to date for this account.")}
        </div>
      )}
      {queue.map((row) => (
        <article key={row.area}>
          <div>
            <Link className="ph-next" to={"/client/" + row.area + "/" + row.items[0].id}>
              <b>{nameOf(t, actions, row.area)}</b>
              <span>{row.items[0].reference}</span>
              {row.due && (
                <small data-urgent={row.urgent}>
                  {nameOf(t, dates, row.area)} · {row.due}
                </small>
              )}
              <ChevronRight size={17} />
            </Link>
            {row.count > 1 && (
              <Link
                className="link ph-more"
                to={"/client/" + row.area + (row.view ? "?view=" + row.view : "")}
              >
                {t("同类待办 · ", "View group · ")}
                {count(row.count)} <ArrowRight size={13} />
              </Link>
            )}
          </div>
        </article>
      ))}
    </section>
  )
}
function Freight({ data: p }: { data: NonNullable<Overview["progress"]> }) {
  const { t } = useLang()
  return (
    <section className="portal-sheet ph-freight">
      <header>
        <h2>
          <PackageSearch size={19} />
          {t("进行中的运输", "Active shipments")}
        </h2>
        <Link className="link" to="/client/jobs?view=live">
          {t("全部 ", "All ")}
          {count(p.live)} <ArrowRight size={14} />
        </Link>
      </header>
      {!!p.attention && (
        <Link className="ph-attention" to="/client/jobs?view=attention">
          {t(
            count(p.attention) + " 票异常或计划待核，请查看最新进度。",
            count(p.attention) + " with exceptions or plans to review.",
          )}
          <ArrowRight size={16} />
        </Link>
      )}
      {p.shipments.map((j) => {
        const Icon = icons[j.mode]
        return (
          <Link className="ph-shipment" to={"/client/jobs/" + j.id} key={j.id} aria-label={j.number}>
            <div>
              <Icon size={18} />
              <b>{j.origin}</b>
              <ArrowRight size={14} />
              <b>{j.destination}</b>
            </div>
            <span>{stageName(t, j.stage, j) || nameOf(t, stages, j.stage)}</span>
            <div>
              <b>{j.number}</b>
              <span>{j.reference || j.house}</span>
            </div>
            <small>
              {j.arrived
                ? t("已到达", "Arrived") + " · " + j.arrived
                : j.eta
                  ? t("预计到达", "ETA") + " · " + j.eta
                  : t("计划待核", "Schedule pending")}
            </small>
          </Link>
        )
      })}
      {!p.live && (
        <div className="ph-zero">{t("当前没有进行中的运输。", "No shipments in progress.")}</div>
      )}
    </section>
  )
}

export default function Home() {
  const { t } = useLang(),
    { grant, refresh } = usePortal()
  const { data: d, error, retry } = useClientData<Overview>("home")
  const quotes = grant.permissions.includes("quotes"),
    booking = grant.permissions.includes("booking")
  if (!d) return <Load error={error} retry={retry} />
  return (
    <section className="portal-page ph-home">
      <div className="portal-heading">
        <div>
          <small>
            {grant.office} · {d.today}
          </small>
          <h1>{grant.customer}</h1>
        </div>
        <div className="actions">
          {quotes && (
            <Link className="btn" to="/client/inquiries/new">
              <FilePlus2 size={16} />
              {t("发起询价", "New enquiry")}
            </Link>
          )}
          {booking && (
            <Link className="btn primary" to="/client/bookings/new">
              <Plus size={16} />
              {t("提交订舱委托", "Request booking")}
            </Link>
          )}
          <button className="btn" onClick={refresh} aria-label={t("刷新", "Refresh")}>
            <RefreshCw size={15} />
          </button>
        </div>
      </div>
      <div className={"ph-layout" + (d.balances ? "" : " ph-single")}>
        <div>
          <ActionList queue={d.queue} />
          {d.progress && <Freight data={d.progress} />}
        </div>
        {d.balances && (
          <aside>
            <section className="portal-sheet ph-balances">
              <header>
                <h2>
                  <WalletCards size={19} />
                  {t("未结账款", "Open balances")}
                </h2>
              </header>
              <div className="ph-ledger">
                <small>
                  {t(
                    "仅统计已向你发布的账单，含暂停核销的款项。",
                    "Only bills released to you, including any balances on hold.",
                  )}
                </small>
                {d.balances.length ? (
                  d.balances.map((b) => (
                    <Link key={b.currency} to={"/client/bills?view=open&currency=" + b.currency}>
                      <b>{b.currency}</b>
                      <strong>{money(b.balance, b.currency)}</strong>
                      <ChevronRight size={16} />
                    </Link>
                  ))
                ) : (
                  <p>{t("已发布账单暂无未结金额。", "No balance due on your published bills.")}</p>
                )}
              </div>
              <footer>
                {d.reviewing !== undefined && (
                  <Link to="/client/receipts?view=pending">
                    {t("待核实付款通知", "Notices in review")} <b>{d.reviewing}</b>
                  </Link>
                )}
                <Link to="/client/statements">
                  {t("查阅对账单", "View statements")} <ArrowRight size={16} />
                </Link>
              </footer>
            </section>
          </aside>
        )}
      </div>
    </section>
  )
}
