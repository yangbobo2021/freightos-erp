// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useParams } from "react-router-dom"
import { ArrowRight, ChevronRight, RefreshCw, Sparkles } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { timestamp } from "../labels"
import { Heading, Load, Empty, Flag, Pager, Spinner, useSubmit } from "../ui"
import { Card } from "../panels"
import {
  apiPath,
  url,
  issue,
  policies,
  strategy,
  type Board,
  type Review,
  type Preference,
  type Detail,
} from "./data"
import { Order, FlightName } from "./booking"
import Proposal from "./proposal"
import "./recovery.css"

function History({ board }: { board: Board }) {
  const { t } = useLang()
  const [page, change] = useState(1)
  const { data, error, retry } = useQuery<Board>(
    page > 1 ? apiPath(board.flight.id) + "?page=" + page : null,
  )
  const b = page === 1 ? board : data
  if (!b) return <Load error={error} retry={retry} />
  if (!b.total) return null
  return (
    <Card title={t("办理记录", "Rebooking history")} flush>
      {b.history.map((h) => (
        <Link className="ar-history" to={url(h.flight, h.id)} key={h.id}>
          <span>
            <b>{h.number}</b> · {h.decisions.length} {t("笔", "bookings")}
          </span>
          <span>
            {h.actor} · {timestamp(h.at)}
          </span>
          <ChevronRight size={15} />
        </Link>
      ))}
      {b.total > 20 && <Pager page={b.page} total={b.total} limit={20} onPage={change} />}
    </Card>
  )
}
function Waiting({ board: b, rerun }: { board: Board; rerun: () => void }) {
  const { t } = useLang(),
    { api } = useApp()
  const pool = b.waiting.filter((r) => !r.blocked)
  const eligible = pool.map((r) => r.id)
  const [selected, select] = useState<number[]>(eligible.length <= b.limit ? eligible : [])
  const [goal, setGoal] = useState<Preference>("deadline")
  const [days, setDays] = useState("7")
  const [via, setVia] = useState("2")
  const [same, restrict] = useState(true)
  const [review, show] = useState<Review>()
  const preview = useSubmit(async (_, key) => {
    const data = {
      ids: selected,
      priority: goal,
      days: Number(days),
      via: Number(via),
      same_carrier: same,
    }
    const result = await api<Review>(apiPath(b.flight.id) + "/preview", {
      version: b.flight.version,
      key,
      data,
    })
    show(result)
    window.scrollTo(0, 0)
  })
  if (review)
    return (
      <Proposal
        review={review}
        edit={() => {
          show(undefined)
          window.scrollTo(0, 0)
        }}
        retry={rerun}
      />
    )
  if (!b.waiting.length)
    return (
      <section className="card">
        <Empty
          action={
            <Link className="link" to={"/work/flights/" + b.flight.id}>
              {t("回到航班", "View flight")} <ArrowRight size={14} />
            </Link>
          }
        >
          {t("该航班没有等待复核的订舱。", "No open booking reviews for this flight.")}
        </Empty>
      </section>
    )
  return (
    <form onSubmit={preview.run} className="ar-grid">
      <Card
        title={t("待复核订舱", "Open bookings") + " · " + b.waiting.length}
        actions={
          <div className="actions">
            {!!eligible.length && eligible.length <= b.limit && (
              <button
                type="button"
                className="link"
                disabled={preview.busy}
                onClick={() => select(selected.length === eligible.length ? [] : eligible)}
              >
                {selected.length === eligible.length
                  ? t("清空选择", "Clear selection")
                  : t("选择全部可办理项", "Select eligible")}
              </button>
            )}
          </div>
        }
        flush
      >
        {b.waiting.map((r) => (
          <div key={r.id} className={"ar-pick" + (selected.includes(r.id) ? " active" : "")}>
            <input
              aria-label={t("选择 ", "Select ") + r.number}
              type="checkbox"
              checked={selected.includes(r.id)}
              disabled={
                preview.busy || !!r.blocked || (!selected.includes(r.id) && selected.length >= b.limit)
              }
              onChange={(e) =>
                select(e.target.checked ? [...selected, r.id] : selected.filter((id) => id !== r.id))
              }
            />
            <div>
              <Order booking={r} />
              {r.blocked && <p className="ar-warn">{issue(t, r.blocked)}</p>}
            </div>
          </div>
        ))}
      </Card>
      <aside>
        <Card title={t("改配偏好", "Planning preferences")}>
          <fieldset className="ar-criteria" disabled={preview.busy}>
            <label>
              {t("优先目标", "Priority")}
              <select value={goal} onChange={(e) => setGoal(e.target.value as Preference)}>
                {Object.entries(policies(t)).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <p>
              {t("先覆盖更多订舱。", "Maximize bookings covered first. ")}
              {strategy(t)[goal]}
            </p>
            <div className="form-grid">
              <label>
                {t("未来天数", "Days ahead")}
                <input
                  type="number"
                  min={1}
                  max={14}
                  required
                  value={days}
                  onChange={(e) => setDays(e.target.value)}
                />
              </label>
              <label>
                {t("最多转机", "Max transfers")}
                <select value={via} onChange={(e) => setVia(e.target.value)}>
                  {[0, 1, 2, 3].map((n) => (
                    <option key={n} value={n}>
                      {n ? t(n + " 次", String(n)) : t("直达", "Direct")}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label className="check">
              <input type="checkbox" checked={same} onChange={(e) => restrict(e.target.checked)} />
              {t("限原未飞段的承运人", "Only carriers on remaining legs")}
            </label>
            <small>
              {t(
                "沿用仍可履约的路径。只比较本机构登记的商业舱位，不代订、不发信。",
                "Keep workable plans. Compare registered commercial space only. No carrier booking or emails.",
              )}
            </small>
            {b.waiting.length > b.limit && (
              <small>
                {t(
                  "每次最多选择 " + b.limit + " 笔。",
                  "Select up to " + b.limit + " bookings per run.",
                )}
              </small>
            )}
            {preview.error && <Flag danger>{preview.error}</Flag>}
            <button className="btn primary" disabled={!selected.length || preview.busy}>
              {preview.busy ? <Spinner /> : <Sparkles size={15} />}
              {t("计算联合方案", "Compare shared space")} · {selected.length}
            </button>
          </fieldset>
        </Card>
      </aside>
    </form>
  )
}

function Desk({ id }: { id: number }) {
  const { t } = useLang()
  const [nonce, next] = useState(0)
  const { data: b, error, retry, loading } = useQuery<Board>(apiPath(id) + "?refresh=" + nonce)
  const refresh = () => next((n) => n + 1)
  if (!b) return <Load error={error} retry={retry} />
  return (
    <div className="ar-page">
      <Heading
        title={t("航班联合改配", "Coordinate rebooking")}
        back={"/work/flights/" + id}
        subtitle={<FlightName flight={b.flight} />}
        actions={
          <button type="button" className="btn" disabled={loading} onClick={refresh}>
            <RefreshCw size={15} />
            {t("刷新待办", "Refresh list")}
          </button>
        }
      />
      <div className="stack">
        <Waiting key={b.flight.version + "-" + nonce} board={b} rerun={refresh} />
        <History board={b} key={"h" + nonce} />
      </div>
    </div>
  )
}

function Receipt({ id, record }: { id: number; record: number }) {
  const { t } = useLang()
  const { data: d, error, retry } = useQuery<Detail>(apiPath(id) + "?record=" + record)
  if (!d) return <Load error={error} retry={retry} />
  return (
    <div className="ar-page">
      <Heading
        back={url(id)}
        title={t("改配记录", "Rebooking record") + " · " + d.number}
        subtitle={d.actor + " · " + timestamp(d.at)}
        actions={
          <Link className="btn" to={url(id)}>
            {t("查看剩余待办", "Remaining reviews")}
            <ArrowRight size={15} />
          </Link>
        }
      />
      <Proposal review={{ proposal: d.proposal, ticket: "", valid_seconds: 0 }} record={d} />
    </div>
  )
}

export default function Recovery() {
  const { id, record } = useParams()
  return record ? <Receipt id={Number(id)} record={Number(record)} /> : <Desk id={Number(id)} />
}
