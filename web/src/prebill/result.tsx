// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ArrowUpRight, CheckCheck } from "lucide-react"
import { useLang } from "../api"
import { amount, states } from "../billing/data"
import type { Result } from "./data"
import "./result.css"

export function RunResult({ result: r }: { result: Result }) {
  const { t } = useLang()
  const status: Record<string, string> = {
    ...states(t),
    moved: t("已转其他账单", "Moved to another bill"),
    removed: t("已移除", "Removed"),
    replaced: t("已另开", "Reissued"),
    void: t("已作废", "Voided"),
  }
  return (
    <div className="advice-run">
      <div className="actions">
        <Link className="link" to={"/bill-runs/" + r.id}>
          {r.number}
          <ArrowUpRight size={15} />
        </Link>
        <b>
          <CheckCheck size={16} /> {t("原始行已入账", "Original lines posted")} {r.posted} /{" "}
          {r.originals}
        </b>
        {!!r.deferred && (
          <small>
            {t("暂留", "Deferred")} {r.deferred}
          </small>
        )}
      </div>
      {r.totals.map((v) => (
        <dl key={v.currency}>
          {[
            [t("首版草稿", "First draft"), v.original],
            [t("当前实开", "Posted now"), v.posted],
            [t("已核销", "Applied"), v.paid],
            [t("未结", "Open"), v.balance],
          ].map(([k, x]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{amount(x, v.currency)}</dd>
            </div>
          ))}
        </dl>
      ))}
      <details>
        <summary>{t("核对原始费用归属", "Check original charges")}</summary>
        <p className="hint">
          {t(
            "只统计原账单上仍有效的原始费用。改版后另加、移走或另开的行均不计入。",
            "Only original charges retained by their first bill count. Additions, transfers and reissues are excluded.",
          )}
        </p>
        {r.lines.map((x) => (
          <div key={x.charge}>
            <span>
              <Link className="link" to={"/charges/" + x.charge}>
                {x.number}
              </Link>
              <Link className="link" to={"/bills/" + x.bill}>
                {x.document} · V{x.edition}
              </Link>
              {x.moved && (
                <Link className="link" to={"/bills/" + x.moved.id}>
                  → {x.moved.number}
                </Link>
              )}
              {x.replacement && (
                <Link className="link" to={"/charges/" + x.replacement.id}>
                  → {x.replacement.number}
                </Link>
              )}
            </span>
            <span>
              {status[x.state] || x.state} {x.day || ""}
              <small>
                {amount(x.original, x.currency)} → {x.actual ? amount(x.actual, x.currency) : "—"}
              </small>
            </span>
          </div>
        ))}
      </details>
    </div>
  )
}
