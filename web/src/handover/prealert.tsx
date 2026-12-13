// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { useLang, useApp } from "../api"
import { timestamp } from "../labels"
import { Flag } from "../ui"
import type { Amount, AirData, OceanData, Decision } from "./transfer"
function amount(a: Amount, unit: string) {
  return [a.pieces + unit, a.weight + " kg", a.volume + " m³"].join(" · ")
}
export function AirBatches({ data }: { data: AirData }) {
  const { t } = useLang()
  const { workspace } = useApp()
  return (
    <div className="stack">
      <div>
        <b>
          {t("已确认航班及分批", "Confirmed flights and allocations")} ·{" "}
          {amount(data.total, t(" 件", " pcs"))}
        </b>
        <p className="xl-caption">
          {t("计划时刻按当前机构时区显示", "Scheduled times in office time zone")} ·{" "}
          {workspace.time_zone}
        </p>
      </div>
      <div className="xl-houses">
        {data.batches.map((b) => (
          <article className="xl-house" key={b.batch}>
            <div className="xl-route">
              {b.batch} · {t("最短转运", "Min. transfer")} {b.minimum} min
            </div>
            {b.flights.map((f) => (
              <div key={f.origin}>
                <b>
                  {f.code} · {f.carrier} · {f.aircraft}
                </b>
                <p>
                  {f.origin} {timestamp(f.depart)} → {f.destination} {timestamp(f.arrive)}
                </p>
              </div>
            ))}
            {b.loads.map((a) => (
              <p key={a.job}>
                {a.job} · {amount(a, t(" 件", " pcs"))}
              </p>
            ))}
          </article>
        ))}
      </div>
    </div>
  )
}
export function OceanUnits({ data: d }: { data: OceanData }) {
  const { t } = useLang()
  return (
    <div className="stack">
      <div>
        <b>
          {d.service === "loose" ? t("非集装箱", "Non-containerized") : d.service.toUpperCase()} ·{" "}
          {amount(d.total, t(" 件", " pcs"))}
        </b>
        <p>
          {d.shipper} → {d.consignee}
        </p>
        <p className="xl-caption">
          {t("承运确认", "Confirmed")} · {d.carrier_ref} · {timestamp(d.at)}
        </p>
      </div>
      <div className="xl-houses">
        {d.units.map((u) => (
          <article className="xl-house" key={u.code}>
            <b>
              {u.code} · {u.equipment}
            </b>
            <p>
              {t("封志", "Seal")} · {u.seal || "—"}
            </p>
            {u.contents.map((a, i) => (
              <p key={i}>
                {a.job} · {amount(a, t(" 件", " pcs"))}
              </p>
            ))}
          </article>
        ))}
      </div>
    </div>
  )
}
export function ServiceReview({ plan }: { plan: Decision }) {
  const { t } = useLang()
  const sea = plan.method === "ocean"
  const s = plan.transport
  if (!s) return null
  return (
    <div className="xl-house">
      <b>
        {sea ? t("外部海运主单", "External master B/L") : t("外部航空主单", "External MAWB")} · {s.mbl} ·{" "}
        {s.count}
        {sea ? t(" 个箱或批次", " containers or lots") : t(" 批", " batches")}
      </b>
      <p>
        {s.etd} → {s.eta} · {amount(s.total, t(" 件", " pcs"))}
      </p>
      <p>
        {sea
          ? t("复用已有货柜", "Existing containers matched")
          : t("复用已有班次", "Existing flights matched")}{" "}
        · {s.existing}
      </p>
      {s.warnings.length > 0 && (
        <Flag danger>
          {t("核对备货、时效或承运人偏差", "Check readiness, dates or carrier changes")} ·{" "}
          {s.warnings.join(" / ")}
        </Flag>
      )}
      {plan.created && (
        <div className="actions">
          <Link
            className="link"
            to={(sea ? "/work/ocean-bookings/" : "/work/air-files/") + plan.created.id}
          >
            {plan.created.number}
          </Link>
          {plan.created.orders.map((v) => (
            <Link key={v.id} className="link" to={"/work/air-bookings/" + v.id}>
              {v.number}
            </Link>
          ))}
        </div>
      )}
    </div>
  )
}
