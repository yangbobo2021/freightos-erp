// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ArrowUpRight, CheckCheck } from "lucide-react"
import { useApp, useLang } from "../api"
import { finance, money } from "../labels"
import { Card } from "../panels"
import { Block } from "../work/blocks"
import type { Basis, Deal, Fee, Terms } from "./data"

function Rate({ deal: d, copy }: { deal: Deal; copy?: () => void }) {
  const { t } = useLang()
  return (
    <div className="ac-deal">
      <Link className="link" to={"/quotes/" + d.id}>
        {d.number}
        <ArrowUpRight size={13} />
      </Link>
      <span>{d.carrier}</span>
      {d.kg ? (
        <span>
          {Number(d.kg)} kg × {d.rate}
          {d.higher && " · " + t("进档", "Higher break")}
          {d.floor && " · " + t("最低收费", "Minimum")}
        </span>
      ) : (
        <span>
          {Number(d.quantity)} · {d.basis}
        </span>
      )}
      <b>
        {d.currency} {money(d.freight, d.currency)}
      </b>
      {copy && (
        <button type="button" className="btn tiny" onClick={copy}>
          {t("带入报价", "Use quoted terms")}
        </button>
      )}
    </div>
  )
}

export function References({ basis: b, copy }: { basis: Basis; copy?: (quote: Deal) => void }) {
  const { t } = useLang()
  return (
    <Card title={t("成交依据", "Agreed freight")} flush>
      {b.jobs.map((j) => (
        <div className="ac-reference" key={j.id}>
          <div>
            <span>
              <Link className="link" to={"/shipments/" + j.id + "?tab=charges"}>
                {j.number} <ArrowUpRight size={13} />
              </Link>{" "}
              · {j.label}
            </span>
            <small>{j.customer}</small>
          </div>
          {j.quote ? (
            <Rate deal={j.quote} copy={copy && b.jobs.length === 1 ? () => copy(j.quote!) : undefined} />
          ) : (
            <small>{t("未关联成交报价", "No accepted quote")}</small>
          )}
        </div>
      ))}
      {b.jobs.length > 1 && (
        <p className="ac-tip">
          {t(
            "拼单需核实主单计费重量，各票进档重量仅供对照。",
            "Use the master’s actual rated weight. Each job may have used a different weight break.",
          )}
        </p>
      )}
      {b.schedule_review && (
        <p className="ac-alert">
          {t(
            "有待复核的航班，请先核实承运安排。",
            "Review the changed flight schedule before relying on it.",
          )}
        </p>
      )}
      <details className="ac-transport">
        <summary>{t("查看托运与航班依据", "Check consignment and flights")}</summary>
        {b.transport.sections.map((s, i) => (
          <Block embedded section={s} key={i} />
        ))}
      </details>
    </Card>
  )
}

function Origin({ fee: f }: { fee: Fee }) {
  const { t } = useLang()
  const { workspace } = useApp()
  const bill = f.bill
  if (bill)
    return (
      <Link className="link" to={"/bills/" + bill.id}>
        {bill.reference || bill.number} · v{bill.edition} <ArrowUpRight size={12} />
      </Link>
    )
  if (f.invoice) return <span>{f.invoice}</span>
  if (f.state === "estimated" && finance.includes(workspace.role))
    return (
      <Link className="link" to={"/bills/new?charge=" + f.id}>
        {t("核对组单", "Review for billing")} <ArrowUpRight size={12} />
      </Link>
    )
  return null
}

export function Fees({
  basis: b,
  terms: d,
  select,
}: {
  basis: Basis
  terms: Terms
  select?: (ids: number[]) => void
}) {
  const { t } = useLang()
  const chosen = new Set(d.charges)
  const eligible = b.charges.filter((f) => f.currency === d.currency && f.freight)
  const names = new Map(b.jobs.map((j) => [j.id, j.number]))
  const rows = select ? b.charges : b.charges.filter((f) => chosen.has(f.id))
  const toggle = (id: number) =>
    select?.(chosen.has(id) ? d.charges.filter((x) => x !== id) : [...d.charges, id])
  return (
    <Card
      title={
        select ? t("对照单票费用", "Match charges") : t("当时选用的费用", "Charges used for comparison")
      }
      flush
      actions={
        select && (
          <>
            {eligible.length > 0 && (
              <button
                className="btn tiny"
                type="button"
                onClick={() => select([...new Set([...d.charges, ...eligible.map((x) => x.id)])])}
              >
                <CheckCheck size={14} />
                {t("勾选同币种空运费", "Select air freight")}
              </button>
            )}
            {d.charges.length > 0 && (
              <button type="button" className="link" onClick={() => select([])}>
                {t("清空", "Clear")}
              </button>
            )}
          </>
        )
      }
    >
      {select && (
        <p className="ac-tip">
          {t(
            "已选 " +
              d.charges.length +
              " 笔。按原件选择对应费用，留意含税口径。仅可选择 " +
              d.currency +
              "。",
            d.charges.length +
              " selected. Check what the original includes, especially tax. " +
              d.currency +
              " only.",
          )}
        </p>
      )}
      {rows.map((f) => {
        const locked = f.currency !== d.currency
        return (
          <div
            key={f.id}
            className={"ac-charge" + (chosen.has(f.id) ? " selected" : "") + (locked ? " excluded" : "")}
          >
            <div>
              <label>
                {select && (
                  <input
                    name={"charge-" + f.id}
                    type="checkbox"
                    aria-label={f.number + " " + f.item}
                    checked={chosen.has(f.id)}
                    disabled={locked}
                    onChange={() => toggle(f.id)}
                  />
                )}
                {f.item}
              </label>
              <small>
                <Link className="link" to={"/charges/" + f.id}>
                  {f.number}
                </Link>{" "}
                · {names.get(f.job)}
              </small>
            </div>
            <div>
              {f.party}
              <small>
                <Origin fee={f} />
              </small>
            </div>
            <div className="ac-distribution">
              <b>
                {f.currency} {money(f.amount, f.currency)}
              </b>
              <small>
                {f.state === "estimated" ? t("预估", "Estimate") : t("已入账", "Invoiced")}
                {f.bill &&
                  f.state === "estimated" &&
                  " · " + t("账单待定 ", "Pending ") + money(f.bill.amount, f.currency)}
              </small>
            </div>
          </div>
        )
      })}
      {!rows.length && <p className="ac-tip">{t("暂无对照费用", "No matching charges")}</p>}
    </Card>
  )
}
