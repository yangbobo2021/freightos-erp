// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useParams } from "react-router-dom"
import { FileCheck2, ChevronRight, Printer } from "lucide-react"
import { useLang } from "../api"
import { type T, money } from "../labels"
import { type Vocabulary, nameOf } from "../movement"
import { Load, Empty, DetailList, Flag } from "../ui"
import { useClientData, usePortal } from "./runtime"
import { PageTitle, SearchField, Reset, Pages, Views, useFilters, type Listing } from "./listing"
import { type Lane, type Totals, Service, CostLines, qty } from "./prices"
import { Action, ClientFile } from "./actions"
import "./quotes.css"

export type ClientQuote = {
  id: number
  version: number
  issued: string
  decision: string | null
  status: string
  converted: boolean
  withdrawn: boolean
  expired: boolean
  number: string
  valid_until: string
  goods: string
  origin: string
  destination: string
  totals: Record<string, string>
}
export type Terms = Lane &
  Totals & {
    quantity: number
    ready: string | null
    expected: string | null
    requested: string | null
    terms: string
    customer: string
    goods: string
    weight: string | null
    volume: string | null
  }
export type OfferDetails = ClientQuote & {
  can_book: boolean
  booking: { id: number; number: string } | null
  digest: string
  copy: Terms
  revision: number
  inquiry: number | null
  shipment: { id: number; number: string } | null
  respond: boolean
  valid: boolean
  replies: { kind: string; event_on: string; evidence: string }[]
}
const states: Vocabulary = {
  issued: ["待回复", "Awaiting reply"],
  received: ["已收悉", "Received"],
  accepted: ["已接受", "Accepted"],
  declined: ["已拒绝", "Declined"],
  change: ["已要求改价", "Revision requested"],
  converted: ["已转单", "Converted"],
  withdrawn: ["已撤回", "Withdrawn"],
  expired: ["已过期", "Expired"],
}
const views: Vocabulary = {
  all: ["全部", "All"],
  waiting: ["待回复", "Awaiting reply"],
  confirmed: ["已接受", "Accepted"],
  closed: ["已结束", "Closed"],
}
function state(t: T, r: ClientQuote) {
  return nameOf(
    t,
    states,
    r.converted
      ? "converted"
      : r.withdrawn
        ? "withdrawn"
        : r.expired && ["issued", "received"].includes(r.status)
          ? "expired"
          : r.status,
  )
}
function price(r: ClientQuote) {
  return Object.entries(r.totals)
    .map(([k, v]) => k + " " + money(v, k))
    .join(" · ")
}
export function QuoteLink({ item: r, query = "" }: { item: ClientQuote; query?: string }) {
  const { t } = useLang()
  return (
    <Link className="cm-entry" to={"/client/quotes/" + r.id + query}>
      <FileCheck2 size={18} />
      <div>
        <b>
          {r.number} · {r.origin} → {r.destination}
        </b>
        <small>
          {r.goods} · {t("有效至", "Valid through")} {r.valid_until}
        </small>
      </div>
      <div>
        <b>{price(r)}</b>
        <span className="cm-result" data-wait={r.status === "issued" && !r.expired && !r.withdrawn}>
          {state(t, r)}
        </span>
      </div>
      <ChevronRight size={16} />
    </Link>
  )
}
export function ClientQuotes() {
  const { t } = useLang(),
    { query } = useFilters()
  const { data, error, retry } = useClientData<Listing<ClientQuote>>("quotes" + query)
  return (
    <section className="portal-page">
      <PageTitle title={t("我的报价", "My quotes")} />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField label={t("查找报价号、线路或品名", "Quote, route or goods")} />
        </div>
        <Views views={views} counts={data?.counts} />
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {!data.results.length && (
              <Empty action={<Reset />}>{t("暂无匹配报价。", "No matching quotes.")}</Empty>
            )}
            {data.results.map((r) => (
              <QuoteLink item={r} key={r.id} query={query} />
            ))}
            <Pages data={data} />
          </>
        )}
      </div>
    </section>
  )
}

function Options({ item: r }: { item: OfferDetails }) {
  const { t } = useLang()
  const choices: Vocabulary = {
    accepted: ["接受报价", "Accept quote"],
    received: ["确认收悉", "Acknowledge receipt"],
    change: ["要求改价", "Request revision"],
    declined: ["拒绝报价", "Decline quote"],
  }
  const effect: Vocabulary = {
    accepted: [
      "货代会再核实运力和出运条件，订舱以实际确认为准。",
      "The forwarder will check capacity and terms. Booking requires separate confirmation.",
    ],
    received: [
      "仅表示已收到，仍可稍后接受、拒绝或要求修改。",
      "This records receipt only. You can decide later.",
    ],
    change: [
      "结束此版报价，请写明需要调整的内容。",
      "This closes this offer. Explain what needs to change.",
    ],
    declined: ["拒绝后此版报价失效。", "This closes this offer."],
  }
  if (!r.respond)
    return r.status === "accepted" && !r.converted && !r.withdrawn ? (
      <Flag>
        {t("已接受报价，等待货代核对出运条件。", "Accepted. Awaiting the forwarder’s review.")}
      </Flag>
    ) : null
  return (
    <div className="portal-sheet cq-options noprint">
      {!r.valid && (
        <Flag danger>
          {t(
            "当前条件需要重新核实，请联系货代或要求改价。",
            "These terms need review. Contact your forwarder or request a revision.",
          )}
        </Flag>
      )}
      <div className="actions">
        {Object.keys(choices)
          .filter((k) => (r.valid ? k !== r.status : ["change", "declined"].includes(k)))
          .map((k) => (
            <Action
              key={k}
              title={nameOf(t, choices, k)}
              path={"quotes/" + r.id}
              version={r.version}
              values={{ action: k, digest: r.digest }}
              style={k === "accepted" ? "btn primary" : "btn"}
              danger={["change", "declined"].includes(k)}
              submit={nameOf(t, choices, k)}
              help={
                <>
                  <b>
                    {r.number} · {price(r)}
                  </b>
                  <p>{nameOf(t, effect, k)}</p>
                </>
              }
              label={t("答复说明或采购参考号", "Reply or purchasing reference")}
            />
          ))}
      </div>
    </div>
  )
}
export function ClientQuoteDetail() {
  const { t } = useLang(),
    { grant } = usePortal(),
    { id } = useParams(),
    path = "quotes/" + id
  const { data: r, error, retry } = useClientData<OfferDetails>(path)
  if (!r) return <Load error={error} retry={retry} />
  const c = r.copy
  return (
    <section className="portal-page">
      <PageTitle
        title={r.number}
        back={["/client/quotes", t("我的报价", "My quotes")]}
        actions={
          <>
            <ClientFile
              path={path + "/copy"}
              name={r.number + "-v" + r.revision + ".json"}
              checksum={r.digest}
              title={t("下载原版 · JSON", "Original · JSON")}
            />
            <button className="btn" onClick={() => window.print()}>
              <Printer size={15} />
              {t("打印", "Print")}
            </button>
          </>
        }
      />
      <article className="portal-sheet cq-offer">
        <div className="portal-line">
          <div>
            <small>
              {grant.office} · {r.issued}
            </small>
            <h2>
              {t("运输报价", "Freight quote")} · {r.number} v{r.revision}
            </h2>
            <b>{c.customer}</b>
          </div>
          <span className="cm-result">{state(t, r)}</span>
        </div>
        <Service item={c} />
        <DetailList
          items={[
            [t("品名", "Goods"), c.goods],
            [t("数量", "Quantity"), qty(c.quantity)],
            [t("毛重", "Gross weight"), c.weight && qty(c.weight) + " kg"],
            [t("体积", "Volume"), c.volume && qty(c.volume) + " m³"],
            [t("有效至", "Valid through"), r.valid_until],
            [t("货好日期", "Ready"), c.ready],
            [t("预计到达", "Expected arrival"), c.expected],
            [t("要求到达", "Requested arrival"), c.requested],
          ]}
        />
        <CostLines value={c} />
        {c.terms && (
          <div>
            <h3>{t("服务条款", "Terms")}</h3>
            <p>{c.terms}</p>
          </div>
        )}
        <small className="file-hash">SHA-256 · {r.digest}</small>
        {(r.inquiry || r.shipment) && (
          <div className="actions noprint">
            {r.inquiry && (
              <Link className="link" to={"/client/inquiries/" + r.inquiry}>
                {t("原始询价", "Enquiry")} ↗
              </Link>
            )}
            {r.shipment && (
              <Link className="link" to={"/client/jobs/" + r.shipment.id}>
                {r.shipment.number} ↗
              </Link>
            )}
          </div>
        )}
      </article>
      {r.can_book && (
        <div className="portal-sheet portal-line noprint">
          <b>{t("继续安排出运", "Arrange shipping")}</b>
          <Link className="btn primary" to={"/client/bookings/new?offer=" + r.id}>
            {t("按此报价订舱", "Book this offer")} <ChevronRight size={15} />
          </Link>
        </div>
      )}
      {r.booking && (
        <Link className="portal-sheet portal-line noprint" to={"/client/bookings/" + r.booking.id}>
          <b>
            {t("订舱委托", "Booking request")} · {r.booking.number}
          </b>
          <ChevronRight size={16} />
        </Link>
      )}
      <Options item={r} />
      {!!r.replies.length && (
        <section className="portal-sheet noprint">
          {r.replies.map((v) => (
            <div key={v.kind} className="portal-line">
              <div>
                <b>
                  {v.event_on} · {nameOf(t, states, v.kind)}
                </b>
                <p>{v.evidence}</p>
              </div>
            </div>
          ))}
        </section>
      )}
    </section>
  )
}
