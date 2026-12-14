// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { useLang } from "./api"
import type { Performance } from "./decisions"

export function Confidence({ value, job = false }: { value: Performance; job?: boolean }) {
  const { t } = useLang()
  const { runs, risk, late, n, weighted_late: weighted } = value
  return (
    <details className="performance">
      <summary>
        {risk === null
          ? t("历史样本不足", "Limited history")
          : t("预计晚到风险 ", "Est. late risk ") + risk + "%"}
        {" · "}
        {runs === undefined
          ? t(`旧版 · ${n} 票`, `Legacy · ${n} jobs`)
          : t(`${runs} 班 · ${n} 票`, `${runs} services · ${n} jobs`)}
      </summary>
      {runs === undefined ? (
        <p>
          {t(
            "旧版按到达记录估计，未合并同班分单。",
            "Earlier estimates used individual arrivals without grouping services.",
          )}{" "}
          {late}/{n} {t("晚到", "late")}
        </p>
      ) : (
        <>
          <p>
            {t(
              "近 365 天，同运输方式、线路及承运人。按首次实际到达对比最新有效预计到达日。",
              "Same mode, route and carrier over 365 days. First actual arrival against the latest confirmed ETA.",
            )}
            {job && t("已排除本票所在班次。", " Excludes this job’s service.")}{" "}
            {t(`共 ${n} 票，晚到 ${late} 票。`, `${late} of ${n} jobs late.`)}
          </p>
          <p>
            {t(
              "按计划出发日和班次合并，同一班次的分单一起计算晚到比例。各班次等权。",
              "Grouped by scheduled departure day and service. Each service contributes its share of late jobs with equal weight.",
            )}{" "}
            {risk === null
              ? t(`至少要有 5 班，还缺 ${5 - runs} 班。`, `Minimum 5 services. Need ${5 - runs} more.`)
              : t(
                  `晚到比例之和经平滑后估计为 (${weighted} + 1) ÷ (${runs} + 2)。`,
                  `Smoothed estimate using the sum of late shares (${weighted} + 1) ÷ (${runs} + 2).`,
                )}
          </p>
          {!!value.examples.length && (
            <span>
              {t(
                "近期各班到达偏差最大的一票，括号内为晚到票数 / 总票数。",
                "Latest services, largest arrival delay per service (late / total).",
              )}
            </span>
          )}
        </>
      )}
      <div className="actions">
        {value.examples.map((x) => (
          <Link className="link" key={x.id} to={"/shipments/" + x.id}>
            {x.number} · {x.days > 0 ? "+" : ""}
            {x.days}d{x.n !== undefined && ` (${x.late}/${x.n})`}
          </Link>
        ))}
      </div>
    </details>
  )
}
