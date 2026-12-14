// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ArrowUpRight, ArrowRight } from "lucide-react"
import { useLang } from "../api"
import { clock } from "../carrier/text"
import { quantity, type Booking, type Service } from "./data"

export function FlightName({ flight: f }: { flight: Service }) {
  const { t } = useLang()
  return (
    <div className="ar-flight">
      <span className={f.state === "cancelled" ? "ar-late" : ""}>
        {f.state === "cancelled" ? t("停航", "Cancelled") : t("班次", "Flight")}
      </span>
      <Link to={"/work/flights/" + f.id} className="link">
        {f.code} <ArrowUpRight size={13} />
      </Link>
      <strong>
        {f.origin.slice(-3)} <ArrowRight size={14} /> {f.destination.slice(-3)}
      </strong>
      <span>{f.carrier}</span>
      <span>{clock(f.depart)}</span>
    </div>
  )
}
export function Order({ booking: r }: { booking: Booking }) {
  const { t } = useLang()
  return (
    <div className="ar-order">
      <div className="ar-top">
        <Link to={"/work/air-bookings/" + r.id} className="link strong">
          {r.number}
          <ArrowUpRight size={14} />
        </Link>
        <Link to={"/work/air-files/" + r.file}>MAWB {r.master}</Link>
        {r.state === "requested" && (
          <span className="ar-warn">{t("待承运确认", "Awaiting confirmation")}</span>
        )}
        {r.tasks.some((x) => x.actual) && (
          <span className="ar-warn">{t("实际衔接不足", "Missed connection")}</span>
        )}
      </div>
      <span>{quantity(t, r)}</span>
      <span>
        {t("现有航段", "Existing")} ·{" "}
        {r.legs.map((f) => f.code + (f.actual_depart ? t("（已飞）", " (flown)") : "")).join(" → ")}
      </span>
      <details>
        <summary>{t("原航段时刻", "Original schedule")}</summary>
        {r.legs.map((f) => (
          <div className="ar-schedule" key={f.hop}>
            <Link className="link" to={"/work/flights/" + f.id}>
              {f.code}
              <ArrowUpRight size={12} />
            </Link>{" "}
            · {f.carrier}{" "}
            {f.state === "cancelled" && <b className="ar-late">{t("停航", "Cancelled")}</b>}
            <p>
              {f.origin.slice(-3)} {clock(f.depart)} → {f.destination.slice(-3)} {clock(f.arrive)}
            </p>
            <p>
              {t("截止", "Cut-off")} · {clock(f.cutoff)}
            </p>
            {f.actual_depart && (
              <p>
                {t("实际", "Actual")} · {clock(f.actual_depart)} → {clock(f.actual_arrive)}
              </p>
            )}
          </div>
        ))}
      </details>
      {r.after && (
        <span>
          {t("继续运输起点", "Continue from")} · {r.origin.slice(-3)} · {clock(r.after)}
        </span>
      )}
      <span>
        {t("最短衔接", "Minimum transfer")} · {r.min_transfer} {t("分钟", "min")}
        {r.ready && " · " + t("备妥 ", "Ready ") + r.ready}
        {r.deadline && " · " + t("交期 ", "Due ") + r.deadline}
      </span>
      <details>
        <summary>
          {t("涉及分单", "Houses")} · {r.loads.length}
        </summary>
        {r.loads.map((h) => (
          <div className="ar-house" key={h.id}>
            <Link to={"/shipments/" + h.shipment} className="link">
              {h.number} <ArrowUpRight size={12} />
            </Link>
            <span>
              {h.customer} · {h.house}
            </span>
            <small>
              {quantity(t, h)}
              {h.deadline && " · " + t("交期 ", "Due ") + h.deadline}
            </small>
          </div>
        ))}
      </details>
    </div>
  )
}
