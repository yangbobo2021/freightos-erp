// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { ChartNoAxesCombined, ChevronRight, RefreshCw, Sparkles } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { money, stages, timestamp } from "../labels"
import { amount } from "../billing/data"
import { Load } from "../ui"
import { changed, type Desk, type Purchase } from "./purchase"
import { purchaseBasis } from "./data"
import { Reconcile } from "./reconcile"
import "./capacity.css"
import "./costs.css"

function Basis({ row: r }: { row: Purchase }) {
  const { t } = useLang()
  const c = r.currency,
    s = r.summary
  return (
    <div className="pc-basis">
      <div className="cp-wrap">
        <Link className="link" to={"/shipments/" + r.shipment + "?tab=charges"}>
          {r.number} · {t(...stages[r.stage])}
        </Link>
        <Link className="link" to={"/work/draws/" + r.draw}>
          {r.draw_number}
        </Link>
      </div>
      <small>
        {r.customer} · {r.carrier}
      </small>
      {r.changed && (
        <b className="cp-warn">
          {t(
            "货量与预留时有变化，请重新确认采购依据。",
            "Quantities changed since allocation. Recheck the agreement.",
          )}
        </b>
      )}
      {s.status === "released" && changed(r) && (
        <b className="cp-warn">
          {t("占用已退还，关联的应付仍有效。", "Capacity released with payables still on file.")}
        </b>
      )}
      <div className="pc-breakdown">
        {r.lines.map((l, i) => (
          <div key={i} className="cp-top">
            <span>
              {l.item}
              <small>{purchaseBasis(l, t)}</small>
            </span>
            <span>{amount(l.buy, c)}</span>
          </div>
        ))}
        <div className="cp-top">
          <b>{t("采购估算", "Planned buy")}</b>
          <b>{amount(r.expected, c)}</b>
        </div>
      </div>
      <dl>
        {(
          [
            [t("关联时金额", "At link"), s.linked],
            [t("未开账预估", "Unbilled"), s.waiting],
            [t("已开账", "Billed"), s.actual],
            [t("差额", "Variance"), s.variance],
            [t("已付", "Paid"), s.paid],
            [t("未付", "Outstanding"), s.outstanding],
          ] as const
        ).map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value === null ? "—" : amount(value, c)}</dd>
          </div>
        ))}
      </dl>
      {r.history.map((h) => (
        <details key={h.id} className="pc-more">
          <summary>
            R{h.revision} · {h.added ? t("补记预估", "Estimates added") : t("关联已有", "Linked")} ·{" "}
            {h.active ? t("生效中", "Active") : t("已解除", "Removed")}
          </summary>
          <p>{h.evidence}</p>
          <small>
            {timestamp(h.at)} · {h.actor}
          </small>
          {h.original.map((o) => (
            <div className="cp-top" key={o.id}>
              <Link className="link" to={"/charges/" + o.id}>
                {o.number} · {o.item}
              </Link>
              <span>{amount(o.amount, o.currency)}</span>
            </div>
          ))}
          {h.removed && (
            <>
              <p>
                {t("解除理由", "Reason")} · {h.reason}
              </p>
              <small>
                {timestamp(h.removed)} · {h.removed_by}
              </small>
            </>
          )}
        </details>
      ))}
    </div>
  )
}

function Review({ row: r, path, may }: { row: Purchase; path: string; may: boolean }) {
  const { t } = useLang()
  const [open, show] = useState(false)
  const { summary: s, currency: c } = r
  return (
    <details className="pc-group" data-job={r.shipment} onToggle={(e) => show(e.currentTarget.open)}>
      <summary>
        <span className="pc-vendor">
          <ChevronRight aria-hidden size={15} />
          <span>
            <b>{r.party}</b>
            <small>
              {r.number} · {r.lines.length}
              {t(" 项", " items")}
            </small>
          </span>
        </span>
        <span>
          <small>{t("采购估算", "Plan")}</small>
          {money(r.expected, c)}
        </span>
        <span>
          <small>{t("已开账", "Billed")}</small>
          {s.actual === null ? "—" : money(s.actual, c)}
        </span>
        <span className={Number(s.variance) > 0 ? "negative" : ""}>
          <small>{t("实际减估算", "Variance")}</small>
          {s.variance === null ? "—" : money(s.variance, c)}
        </span>
        <span className={changed(r) ? "cp-warn" : s.status === "issued" ? "pc-match" : ""}>
          {t(...r.label)}
          {r.changed && <small>{t("货量变化", "Cargo changed")}</small>}
        </span>
      </summary>
      {open && (
        <div className="pc-body">
          <Basis row={r} />
          <Reconcile key={r.ticket || "read"} row={r} path={path} may={may} />
        </div>
      )}
    </details>
  )
}

export default function ContractCosts({ id }: { id: string }) {
  const { t } = useLang(),
    { ask } = useApp()
  const path = "capacity/" + id + "/costs"
  const q = useQuery<Desk>(path)
  const [view, set] = useState("all"),
    [term, find] = useState("")
  if (!q.data) return <Load error={q.error} retry={q.retry} />
  const { rows, currency, may } = q.data
  if (!rows.length) return null
  const status = {
    all: rows,
    open: rows.filter((r) => r.available),
    changed: rows.filter(changed),
    released: rows.filter((r) => r.state === "released"),
  }
  const filtered = status[view as keyof typeof status].filter((r) =>
    [
      r.party,
      r.number,
      r.draw_number,
      r.customer,
      r.carrier,
      ...r.checked.flatMap((c) => [c.number, c.invoice, c.bill?.number]),
    ]
      .join(" ")
      .toLowerCase()
      .includes(term.trim().toLowerCase()),
  )
  return (
    <section className="card pc-desk cp-stack" aria-busy={q.loading} inert={q.loading}>
      <div className="cp-top">
        <h2>
          {t("合同采购核对", "Contract purchases")} · {currency}
        </h2>
        <div className="cp-wrap">
          <Link
            className="plain cp-wrap"
            to={"/analytics?report=contractcost&metric=variance&group=party&currency=" + currency}
          >
            <ChartNoAxesCombined size={15} />
            {t("按供应商分析", "By supplier")}
          </Link>
          <button
            className="plain cp-wrap"
            onClick={() =>
              ask({
                runLocally: true,
                question:
                  t("本月合同采购偏差按供应商 ", "contract purchase variance by supplier this month ") +
                  currency,
              })
            }
          >
            <Sparkles size={15} />
            {t("询问本月偏差", "Ask about this month")}
          </button>
          <button className="icon" aria-label={t("刷新采购核对", "Refresh purchases")} onClick={q.retry}>
            <RefreshCw size={15} />
          </button>
        </div>
      </div>
      <p className="hint">
        {t(
          "按每笔占用的供应商核对含税金额。同组关联应付全部开账后显示差额，退还、暂停或冲销的组除外。",
          "Compare gross costs for each supplier on a draw. Variance appears when all linked payables are billed. Releases, holds and reversals are excluded.",
        )}
      </p>
      <div className="cp-top pc-filters">
        <div className="cp-wrap">
          {(
            [
              ["all", t("全部", "All")],
              ["open", t("待关联", "Unmatched")],
              ["changed", t("关注", "Review")],
              ["released", t("已退还", "Released")],
            ] as const
          ).map(([k, label]) => (
            <button key={k} className="plain" aria-pressed={view === k} onClick={() => set(k)}>
              {label} {status[k].length}
            </button>
          ))}
        </div>
        <input
          type="search"
          aria-label={t("筛选采购", "Filter purchases")}
          placeholder={t("供应商、单票、账单号", "Supplier, shipment, invoice")}
          value={term}
          onChange={(e) => find(e.target.value)}
        />
      </div>
      <div className="pc-list">
        {filtered.map((r) => (
          <Review key={r.draw + "-" + r.slot} row={r} path={path} may={may} />
        ))}
        {!filtered.length && (
          <p className="hint">{t("没有符合筛选条件的采购。", "No matching purchase.")}</p>
        )}
      </div>
    </section>
  )
}
