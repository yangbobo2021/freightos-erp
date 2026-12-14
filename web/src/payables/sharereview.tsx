// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ArrowUpRight } from "lucide-react"
import { useLang } from "../api"
import { money } from "../labels"
import { bases, measurements, reasons, type Basis, type Result, type Scope } from "./shares"
import "./sharing.css"

export function History({ scope: s }: { scope: Result | Scope }) {
  const { t } = useLang()
  const seen = Object.entries(s.history.counts)
  if (!seen.length) return null
  return (
    <div className="sc-history">
      <strong>
        {t("历史分摊", "Prior allocations")} ·{" "}
        {seen.map(([b, v]) => bases(t)[b as Basis] + " × " + v).join(" / ")}
      </strong>
      <p>
        {t(
          "同一供应商、币种、运输方式和费用名下已复核的原件。只统计未受更正影响的账单。",
          "Reviewed sources for this supplier, currency, mode and cost label. Bills with credits are excluded.",
        )}
      </p>
      {s.history.basis ? (
        <p>
          {t("常用依据", "Consistent basis")} · {bases(t)[s.history.basis]}
        </p>
      ) : (
        <p>
          {t(
            "样本不足、方法有差异或需要逐票指定。",
            "Too few consistent examples or manual amounts used.",
          )}
        </p>
      )}
    </div>
  )
}

export function Evidence({
  result: r,
  reason,
  other = [],
  compact = false,
}: {
  result: Result
  reason?: string
  other?: number[]
  compact?: boolean
}) {
  const { t } = useLang(),
    code = r.currency,
    unit = bases(t)[r.basis]
  const show = (value: string) => money(value, code)
  const group = r.group
  const collided = r.parts.filter((p) => other.includes(p.charge))
  return (
    <div className={"sc-result" + (compact ? " compact" : "")}>
      <div className="sc-heading">
        <Link target="_blank" to={"/consols/" + group.id} className="link">
          {group.number}
          <ArrowUpRight size={13} />
        </Link>
        <span>
          {group.master} · {group.origin} → {group.destination}
        </span>
        <strong>
          {unit} · {r.parts.length} {t("票", "jobs")}
        </strong>
      </div>
      {r.increment && (
        <small>
          {r.divisor ? t("折重除数 ", "Divisor ") + r.divisor + " · " : ""}
          {t("逐票进位", "Round up per job")} {r.increment}
        </small>
      )}
      <div className="sc-totals">
        <span>
          {t("原件含税", "Source gross")} · {code}
          <b>{show(r.source.amount)}</b>
        </span>
        <span>
          {t("内含税", "Tax included")}
          <b>{show(r.source.tax)}</b>
        </span>
        <span>
          {t("未税成本", "Net cost")}
          <b>{show(r.net)}</b>
        </span>
        <span>
          {t("原预估", "Estimates")}
          <b>{show(r.estimate)}</b>
        </span>
      </div>
      {r.parts.map((p) => (
        <div className="sc-part" key={p.charge}>
          <div>
            <div className="sc-heading">
              <Link className="link" target="_blank" to={"/shipments/" + p.shipment}>
                {p.job} <ArrowUpRight size={12} />
              </Link>
              <span>{p.house}</span>
              <span>{p.customer}</span>
            </div>
            <div className="sc-heading">
              <Link className="link" target="_blank" to={"/charges/" + p.charge}>
                {p.number} <ArrowUpRight size={12} />
              </Link>
              <span>{p.item}</span>
              {!p.suggested && <small>{t("手选", "Manual match")}</small>}
            </div>
            <small>
              {measurements(t, p.measures)}
              {p.factor && " · " + t("分摊权重 ", "Weighting ") + p.factor}
            </small>
          </div>
          <div className="sc-values">
            <span>
              {t("含税", "Gross")}
              <b>{show(p.amount)}</b>
            </span>
            <span>
              {t("内含税", "Tax")}
              <b>{show(p.tax)}</b>
            </span>
            <span>
              {t("未税", "Net")}
              <b>{show(p.net)}</b>
            </span>
            <span>
              {t("原预估", "Estimate")}
              <b>{show(p.estimate)}</b>
            </span>
            <span>
              {t("含税差额", "Gross variance")}
              <b>{other.includes(p.charge) ? t("合并核对", "Combined") : show(p.variance)}</b>
            </span>
          </div>
        </div>
      ))}
      {!!collided.length && (
        <p className="sc-warning">
          {t(
            "下列预估也出现在其他原件行，送审时按费用合并。",
            "The following charges also appear on other lines and will be combined.",
          )}{" "}
          {collided.map((p) => p.number).join(" / ")}
        </p>
      )}
      {!!r.omitted.length && (
        <details className="sc-warning">
          <summary>
            {t("未参与分摊", "Excluded jobs")} · {r.omitted.length}
          </summary>
          {r.omitted.map((o) => (
            <div key={o.id}>
              {o.number} {o.house} · {reasons(t)[o.reason]}
            </div>
          ))}
        </details>
      )}
      {r.anchor !== "master" && (
        <p className="sc-warning">
          {t(
            "原件引用与集运或主单号未直接对应，请核实选择依据。",
            "Source reference does not identify this consolidation directly. Check your evidence.",
          )}
        </p>
      )}
      {!compact && <History scope={r} />}
      {reason && (
        <p className="sc-reason">
          {t("分摊依据", "Allocation evidence")} · {reason}
        </p>
      )}
    </div>
  )
}

export function SharedRow({
  result: r,
  reason,
  other,
}: {
  result: Result
  reason: string
  other: number[]
}) {
  const { t } = useLang()
  return (
    <div className="sc-record" id={"allocation-" + r.line}>
      <div className="sc-heading">
        <b>
          {r.line}. {r.source.item}
        </b>
        <span>{r.source.ref}</span>
        <strong>{t("多票分摊", "Shared cost")}</strong>
      </div>
      <Evidence result={r} reason={reason} other={other} />
    </div>
  )
}
