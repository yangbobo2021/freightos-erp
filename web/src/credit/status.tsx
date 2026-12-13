// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { useLang } from "../api"
import { Flag } from "../ui"
import { gates, reasons, type Check } from "./data"

export function CreditStatus({
  check,
  job,
  customer,
}: {
  check?: Check
  job: number
  customer: number
}) {
  const { t } = useLang()
  if (!check?.controlled || !check.blocked.length) return null
  return (
    <Flag danger>
      {check.blocked.map((g) => gates(t)[g]).join(" / ")} ·{" "}
      {t("请联系财务核对信用条件", "Contact finance before proceeding")}
      {check.details && (
        <div className="actions">
          {check.details[check.blocked[0]]
            .filter((v) => v.stopped)
            .map((v) => (
              <Link
                key={v.currency}
                className="link"
                to={
                  v.policy
                    ? "/credit/" + v.policy + "?shipment=" + job + "&gate=" + check.blocked[0]
                    : "/credit?customer=" + customer
                }
              >
                {v.currency} · {reasons(v, t)} ↗
              </Link>
            ))}
        </div>
      )}
    </Flag>
  )
}
