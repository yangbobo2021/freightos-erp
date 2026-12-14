// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { Check, ArrowRight, ChevronRight, Clock, CircleHelp, Pin, ArrowDownRight } from "lucide-react"
import { useLang } from "../api"
import { money } from "../labels"
import { bases, icons, modeLabel, nameOf } from "../movement"
import {
  choice,
  direction,
  jobInfo,
  methods,
  reasons,
  statuses,
  strategies,
  type Assignment,
  type Offer,
  type Plan,
} from "./data"
import "./capacity.css"

function Impact({ offer: o, selected }: { offer: Offer; selected: boolean }) {
  const { t } = useLang()
  if (o.reasons.length)
    return <span className="cp-warn">{o.reasons.map((r) => nameOf(t, reasons, r)).join(" · ")}</span>
  if (selected)
    return (
      <span className="cp-picked">
        <Check size={15} />
        {t("已选入", "Selected")}
      </span>
    )
  if (o.shortfall && o.shortfall !== "0")
    return (
      <span className="cp-warn">
        {t("改选还差 ", "Short by ")}
        {o.shortfall}
        {o.competing?.length ? " · " + t("同池 ", "Shares pool with ") + o.competing.join(", ") : ""}
      </span>
    )
  return <span className="muted">{t("可替换", "Available")}</span>
}
function Risk({ o }: { o: Offer }) {
  const { t } = useLang()
  const h = o.history
  if (!h) return null
  return (
    <span>
      {h.risk !== null ? t("迟到风险 ", "Late risk ") + h.risk + "%" : t("样本不足", "Limited data")}
      {" · "}
      {h.runs}
      {t(" 班", " services")}
    </span>
  )
}
function Basis({ o }: { o: Offer }) {
  const { t } = useLang()
  const p = o.projection
  return (
    <div className="cp-basis">
      <section>
        <b>{t("协议与运价", "Agreement and tariff")}</b>
        <div className="cp-wrap">
          <Link className="link" to={"/work/quotas/" + o.id}>
            {o.number}
          </Link>
          <Link className="link" to={"/work/allotments/" + o.pool}>
            {o.reference}
          </Link>
          {o.rate && (
            <Link className="link" to={"/rates/" + o.rate}>
              {o.rate_number} · v{o.revision}
            </Link>
          )}
        </div>
        {o.valid_from && (
          <div>
            {o.valid_from} → {o.valid_until} · {nameOf(t, bases, o.basis || "")}
            {o.increment && !["job", "unit"].includes(o.basis || "") && (
              <>
                {" "}
                · {t("进位 ", "Step ")}
                {o.increment}
              </>
            )}
            {o.basis === "chargeable" && o.divisor && (
              <>
                {" "}
                · {t("体积除数 ", "Divisor ")}
                {o.divisor}
              </>
            )}
          </div>
        )}
        {o.terms && <div>{o.terms}</div>}
        {o.lines?.map((l, i) => (
          <div className="cp-fee" key={i}>
            <span>
              {l.item} · {l.party}
              <small>
                {t("计量 ", "Base ")}
                {l.units}
                {!l.rated && l.unit && (
                  <>
                    {" "}
                    × {l.unit}
                    {l.minimum && (
                      <>
                        {" "}
                        · {t("最低 ", "Min. ")}
                        {l.minimum}
                      </>
                    )}
                  </>
                )}
                {l.rated && (
                  <>
                    {" "}
                    · {t("计费 ", "Rated ")}
                    {l.rated.units} × {l.rated.unit}
                    {l.rated.higher && t(" · 采用较高起重档", " · Higher break")}
                    {l.rated.floor && t(" · 最低价", " · Minimum")}
                  </>
                )}
              </small>
            </span>
            <b>
              {o.currency} {money(l.buy, o.currency)}
            </b>
          </div>
        ))}
      </section>
      {p && (
        <section>
          <b>{t("时间与配额", "Dates and quota")}</b>
          <div>
            {t("本票需 ", "Required ")}
            {p.amount} · {t("客户保留 ", "Protected ")}
            {p.protected} · {nameOf(t, bases, o.measure)}
          </div>
          {p.latest && (
            <div>
              {t("最迟备妥 ", "Ready by ")}
              {p.latest}
            </div>
          )}
          {p.schedule.map((s, i) => (
            <div className="cp-segment" key={i}>
              <span>
                {s.origin} → {s.destination} · {s.service}
              </span>
              <small>
                {s.depart} → {s.arrive} · {s.calendar} v{s.version}
              </small>
            </div>
          ))}
          <div>
            {t("交付日历 ", "Delivery calendar ")}
            {p.calendar} · {p.arrival}
          </div>
        </section>
      )}
      {o.history && (
        <section>
          <b>{t("过去 365 天同线路实绩", "Lane history over 365 days")}</b>
          <div>
            {o.history.n > 0 && (
              <>
                {o.history.late} / {o.history.n} {t("票晚到", "late shipments")} ·{" "}
              </>
            )}{" "}
            <Risk o={o} />
          </div>
          <div className="cp-wrap">
            {o.history.examples.map((x) => (
              <Link className="link" key={x.id} to={"/shipments/" + x.id}>
                {x.number} · {direction(x.days)}
                {t("天", "d")}
              </Link>
            ))}
          </div>
          <small>
            {t(
              "每班等权，至少 5 班才估算风险。每班列出偏差最大的一票。",
              "Equal service weights. Risk needs five services. Examples show the largest delay per service.",
            )}
          </small>
        </section>
      )}
    </div>
  )
}
function Option({ o, chosen }: { o: Offer; chosen: boolean }) {
  const { t } = useLang()
  return (
    <details className={"cp-option" + (chosen ? " cp-current" : "")}>
      <summary>
        <span className="cp-wrap">
          <ChevronRight size={15} />
          <span>
            <strong>{o.carrier}</strong>
            <small>
              {o.number} · {o.protected ? t("专属", "Dedicated") : t("共享", "Shared")}
            </small>
          </span>
        </span>
        <span>
          {o.currency && (
            <b>
              {o.currency} {o.buy ? money(o.buy, o.currency) : "—"}
            </b>
          )}
          {!chosen && o.difference !== undefined && (
            <small>
              {t("差额 ", "Delta ")}
              {direction(money(o.difference, o.currency))}
            </small>
          )}
        </span>
        <span>
          {o.projection && (
            <>
              <span className="nowrap">{o.projection.departure}</span> →{" "}
              <span className="nowrap">{o.projection.arrival}</span>
            </>
          )}
          <small>
            <Risk o={o} />
          </small>
        </span>
        <span>
          {t("可用 ", "Free ")}
          {o.remaining}
          {o.joint_remaining !== undefined ? " → " + o.joint_remaining : ""}
          <small>
            {nameOf(t, bases, o.measure)}
            {o.projection ? " · " + t("需 ", "Need ") + o.projection.amount : ""}
          </small>
        </span>
        <Impact offer={o} selected={chosen} />
      </summary>
      <Basis o={o} />
    </details>
  )
}
export function Overview({ plan }: { plan: Plan }) {
  const { t } = useLang()
  const { summary: s, currency: c } = plan
  const priority = plan.rows.filter((j) => j.priority).length
  return (
    <section className="card cp-overview">
      <div className="cp-kpis">
        <div>
          <small>{t("可预留 / 全部", "Selected / requested")}</small>
          <b>
            {s.count} / {s.requested}
          </b>
        </div>
        <div>
          <small>{t("采购估算", "Purchase estimate")}</small>
          <b>
            {c} {money(s.buy, c)}
          </b>
        </div>
        <div>
          <small>{priority ? t("优先票已安排", "Priority covered") : t("未分配", "Unassigned")}</small>
          <b>{priority ? s.priority + " / " + priority : s.requested - s.count}</b>
        </div>
        <div>
          <small>{t("历史样本不足", "Limited history")}</small>
          <b>{s.unknown}</b>
        </div>
      </div>
      <div className="cp-band">
        <span>
          {nameOf(t, strategies, plan.strategy)} · {nameOf(t, methods, plan.status)}
        </span>
        <span>{plan.as_of}</span>
      </div>
      {s.pools.length > 0 && (
        <details className="cp-pools">
          <summary>
            <ChevronRight size={16} /> {t("承运合同余额", "Contract balances")} · {s.pools.length}
          </summary>
          {s.pools.map((p) => (
            <div key={p.id}>
              <Link className="link" to={"/work/allotments/" + p.id}>
                {p.carrier} · {p.reference}
              </Link>
              <span>
                {nameOf(t, bases, p.measure)} · {t("本批占用 ", "This batch ")}
                {p.amount}
              </span>
              <span>
                {p.free} <ArrowRight size={13} /> {p.after} · {t("其中保护 ", "Protected ")}
                {p.protected} · {t("可共享 ", "Shared ")}
                {p.shared}
              </span>
            </div>
          ))}
        </details>
      )}
    </section>
  )
}
export type Change = { manual: string; reason: string }
export function Slice({
  row: r,
  change,
  update,
  prior,
}: {
  row: Assignment
  change?: Change
  update?: (m: Change) => void
  prior?: Assignment
}) {
  const { t } = useLang()
  const pick = choice(r),
    Icon = icons[r.mode]
  const changed = prior && prior.choice !== r.choice
  const alt = r.options.find((o) => o.id === r.cheaper)
  return (
    <article className={"card cp-slice" + (!pick ? " cp-open" : "")} data-job={r.id}>
      <header>
        <div className="cp-wrap">
          <span className="cp-id">
            <Icon size={16} />
            <Link to={"/shipments/" + r.id}>{r.number}</Link>
          </span>
          <b>{r.customer_name}</b>
          <span>
            {r.origin} → {r.destination}
          </span>
          {r.priority && <span className="cp-tag">{t("优先", "Priority")}</span>}
          {r.deadline && (
            <span className="cp-wrap">
              <Clock size={13} />
              {t("交期 ", "Due ")}
              {r.deadline}
            </span>
          )}
        </div>
        <strong className={pick ? "accent" : "cp-warn"}>
          {nameOf(t, statuses, r.status)}
          {pick ? " · " + pick.carrier : ""}
        </strong>
      </header>
      <p className="hint">
        {modeLabel(t, r)} · {jobInfo(r, t)}
      </p>
      {alt && alt.difference && (
        <div className="cp-tradeoff">
          {t("单独核算时，", "Priced alone, ")}
          <b>
            {alt.carrier} · {alt.number}
          </b>
          {t(" 便宜 ", " costs ")}
          {alt.currency} {money(alt.difference.replace(/^-/, ""), alt.currency)}
          {t("。", " less. ")}
          {alt.shortfall !== "0" && alt.competing?.length ? (
            <>
              {t("保留同一合同下 ", "Keeping ")}
              {alt.competing.join(", ")}
              {t(" 的安排，改选还差 ", " in place leaves a shortfall of ")}
              {alt.shortfall}{" "}
              {alt.measure === "unit" ? t("个运输单元", "units") : nameOf(t, bases, alt.measure)}
              {t("。", ".")}
            </>
          ) : null}
          {alt.shortfall === "0" && alt.days_difference !== undefined && alt.days_difference > 0 && (
            <>
              {t("当前选项可提前 ", "Selected delivery is ")}
              {alt.days_difference}
              {t(" 天交付。", " days earlier.")}
            </>
          )}
        </div>
      )}
      {(r.quote || r.consol || r.ocean || r.linehaul) && (
        <div className="cp-refs">
          {r.quote && (
            <Link to={"/quotes/" + r.quote.id}>
              {r.quote.number} · {r.quote.carrier}
            </Link>
          )}
          {r.consol && (
            <Link to={"/consols/" + r.consol.id}>
              {r.consol.number} · {r.consol.carrier} · {r.consol.etd} → {r.consol.eta}
            </Link>
          )}
          {r.ocean && <Link to={"/work/ocean-bookings/" + r.ocean.id}>{r.ocean.number}</Link>}
          {r.linehaul && <Link to={"/work/carrier-orders/" + r.linehaul.id}>{r.linehaul.number}</Link>}
        </div>
      )}
      {changed && (
        <div className="cp-shift">
          <ArrowDownRight size={15} />
          {t("重新分配", "Reassigned")} · {choice(prior)?.carrier || t("未安排", "Unassigned")} →{" "}
          {pick?.carrier || t("未安排", "Unassigned")}
        </div>
      )}
      {!r.options.length && (
        <p className="cp-none">
          <CircleHelp size={15} />{" "}
          {t(
            "未找到匹配线路、方向、货类、装载单元和客户的合同。",
            "No agreement matches the lane, direction, cargo, equipment and customer.",
          )}{" "}
          <Link className="link" to="/work/quotas">
            {t("查看协议", "View agreements")}
          </Link>
        </p>
      )}
      {r.options.map((o) => (
        <Option key={o.id} o={o} chosen={r.choice === o.id} />
      ))}
      {change && update ? (
        <div className="cp-manual">
          <label>
            <Pin size={14} />
            <select
              aria-label={t("选择安排 ", "Assign ") + r.number}
              value={change.manual}
              onChange={(e) =>
                update({ manual: e.target.value, reason: e.target.value ? change.reason : "" })
              }
            >
              <option value="">{t("按目标推荐", "Use recommendation")}</option>
              {r.options
                .filter((o) => !o.reasons.length)
                .map((o) => (
                  <option key={o.id} value={o.id}>
                    {t("指定 ", "Pin ")}
                    {o.carrier} · {o.number}
                  </option>
                ))}
              <option value="skip">{t("本批暂缓", "Defer")}</option>
            </select>
          </label>
          {change.manual && (
            <input
              maxLength={300}
              aria-label={t("调整理由 ", "Reason ") + r.number}
              value={change.reason}
              required
              placeholder={t("填写指定或暂缓的依据", "Reason for pinning or deferring")}
              onChange={(e) => update({ ...change, reason: e.target.value })}
            />
          )}
        </div>
      ) : (
        r.reason && (
          <p className="cp-note">
            {t("人工调整", "Manual choice")} · {r.reason}
          </p>
        )
      )}
    </article>
  )
}

export default function Archive({ plan }: { plan: Plan }) {
  const { t } = useLang()
  return (
    <div className="cp-stack">
      <h3>{t("确认时的选路依据", "Plan at confirmation")}</h3>
      <Overview plan={plan} />
      {plan.rows.map((r) => (
        <Slice key={r.id} row={r} />
      ))}
    </div>
  )
}
