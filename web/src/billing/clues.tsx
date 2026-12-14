// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Sparkles } from "lucide-react"
import { Link } from "react-router-dom"
import { useApp, useLang } from "../api"
import { money } from "../labels"
import { heading, type File, type Side } from "./basis"

function Links({ items }: { items: { name: string; to: string }[] }) {
  return (
    <div className="actions">
      {items.map((x) => (
        <Link className="link" key={x.to} to={x.to}>
          {x.name}
        </Link>
      ))}
    </div>
  )
}
export function Clues({ file, only }: { file: File; only?: Side }) {
  const { t } = useLang(),
    { ask } = useApp()
  const { quote, differences, orders, history: h } = file.clues
  const shown = (item: { direction: Side }) => !only || item.direction === only
  const prices = differences.filter(shown),
    patterns = h.patterns.filter(shown),
    purchases = only === "AR" ? [] : file.clues.purchases,
    tasks = only === "AR" ? [] : orders
  const total = prices.length + patterns.length + tasks.length + purchases.length
  if (only && !total) return null
  return (
    <section className="fee-clues">
      <div className="actions">
        <Sparkles size={16} aria-hidden />
        <strong>{t("计费核对线索", "Billing clues")}</strong>
        {!only && (
          <button
            type="button"
            className="plain"
            onClick={() =>
              ask({
                shipment: file.shipment,
                number: file.number,
                runLocally: true,
                question: t("核对计费缺项", "Check billing gaps"),
              })
            }
          >
            {t("问助手", "Ask assistant")}
          </button>
        )}
      </div>
      {quote && (
        <div className="actions">
          <span>
            {prices.length
              ? t("成交报价有待核项目", "Compare the accepted quote")
              : t("报价项目均有同名同币同额记录", "Quoted totals match by item and currency")}
          </span>
          <Link className="link" to={quote.to}>
            {quote.name}
          </Link>
        </div>
      )}
      {prices.map((r, i) => (
        <article key={i}>
          <b>
            {heading(t, r.direction)} · {r.item}
          </b>
          <span>
            {t("报价 ", "Quote ")}
            {r.currency} {money(r.quoted, r.currency)} ·{" "}
            {r.recorded === null
              ? t("未见同名同币费用", "No matching charge in this currency")
              : t("已录 ", "Recorded ") + r.currency + " " + money(r.recorded, r.currency)}
          </span>
          {!!r.examples.length && <Links items={r.examples} />}
        </article>
      ))}
      {tasks.map((x) => (
        <article key={x.to}>
          <b>{t("先核实承运委托，避免重复登记应付", "Check this order before adding a payable")}</b>
          <span>
            {x.state === "review"
              ? t("成本待审", "Cost in review")
              : t("成本已核准，待关联", "Cost approved, not yet linked")}
          </span>
          <Links items={[x]} />
        </article>
      ))}
      {purchases.map((r, i) => (
        <article key={r.draw + i}>
          <b>
            {t("合同采购", "Contract purchase")} · {r.party} · {t(...r.label)}
          </b>
          <span>
            {t("估算 ", "Plan ")}
            {r.currency} {money(r.expected, r.currency)}
            {r.actual !== null &&
              " · " + t("已开账 ", "Billed ") + r.currency + " " + money(r.actual, r.currency)}
            {r.variance !== null &&
              " · " + t("差额 ", "Variance ") + r.currency + " " + money(r.variance, r.currency)}
            {r.changed && t(" · 货量有变化", " · Cargo changed")}
          </span>
          <Links items={[r]} />
        </article>
      ))}
      {patterns.map((r) => (
        <article key={r.direction + r.item}>
          <b>
            {heading(t, r.direction)} · {r.item}
          </b>
          <span>
            {t(
              "同类业务中出现 " + r.matches + " / " + r.sample + " 票，涉及 " + r.bills + " 张账单",
              r.matches + " / " + r.sample + " comparable jobs across " + r.bills + " bills",
            )}
          </span>
          <Links items={r.examples} />
        </article>
      ))}
      {!!total && (
        <small>
          {t(
            "请先核对项目别名、结算约定与原始凭据。差异不代表欠款。",
            "Check aliases, billing terms and originals. A difference alone establishes no debt.",
          )}
        </small>
      )}
      {!only && (
        <details>
          <summary>
            {t("历史比对范围", "Historical comparison")} · {t("应收", "AR")} {h.samples.AR} /{" "}
            {t("应付", "AP")} {h.samples.AP}
          </summary>
          <small>
            {t(
              "近 " +
                h.days +
                " 天同客户、线路、方式、方向、货类、直单方式、设备和条款，最近 " +
                h.limit +
                " 票内找到 " +
                h.closed +
                " 票已结案。各侧至少 5 票有独立核准并结清的账单，项目出现率达到 80% 且见于至少 3 张账单时才提示。最多显示 6 项，不推算价格。",
              "Prior " +
                h.days +
                " days, same customer, lane, mode, direction, cargo, direct status, equipment and terms. " +
                h.closed +
                " closed jobs in the latest " +
                h.limit +
                ". On each side, at least five jobs with independently approved, settled charges are needed. Items must appear on 80% of those jobs and at least three bills. Up to six suggestions, without pricing.",
            )}
          </small>
        </details>
      )}
    </section>
  )
}
