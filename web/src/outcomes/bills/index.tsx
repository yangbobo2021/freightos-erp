// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ArrowUpRight, Landmark, Receipt, Scale, History } from "lucide-react"
import { useApp, useLang } from "../../api"
import { finance, money, timestamp } from "../../labels"
import { nameOf } from "../../movement"
import { side, states } from "../../billing/data"
import { outcomes, actions, type PromiseRecord } from "../../collections/data"
import { stages } from "../../funds/model"
import { Card, Copy } from "../../panels"
import type { Brief } from "../../decisions"
import { DetailList } from "../../ui"
import { OutcomeCard } from "../index"
import { ChangeCheck, useImpact } from "../impact"
import { Handover } from "../referrals"
import { Choices } from "./confirm"
import { explanations, type LedgerView, type Settlement } from "./data"
import "./bills.css"

function PromiseStatus({ p, c }: { p: PromiseRecord; c: string }) {
  const { t } = useLang()
  return (
    <div className="bill-promise">
      <strong>
        {p.number} · {outcomes(t)[p.state]}
      </strong>
      <span>
        {t("付款承诺", "Promise")} {p.by} · {c} {money(p.amount, c)}
      </span>
      <span>
        {t("已兑现", "Received")} {money(p.paid, c)} · {t("未兑现", "Remaining")} {money(p.remaining, c)}
      </span>
    </div>
  )
}

export function BillResult({ fact: b }: { fact: Settlement }) {
  const { t } = useLang()
  const o = b.output,
    c = b.currency
  const payment = b.direction === "AP"
  const labels: Record<string, string> = payment ? stages(t) : actions(t)
  return (
    <div className="bill-conclusion">
      <Link className="link" to={"/bills/" + b.id}>
        {b.number} · {states(t)[b.state] || b.state}
        <ArrowUpRight size={14} />
      </Link>
      {o && (
        <Link className="link" to={o.to}>
          {o.number} · {labels[o.state] || o.state} {o.owner || ""} {o.due || ""}{" "}
          <ArrowUpRight size={14} />
        </Link>
      )}
      {o?.active === false && <small>{t("整户已有后续跟进", "Newer account activity exists")}</small>}
      <dl>
        <div>
          <dt>{t("决策时未结", "Open at decision")}</dt>
          <dd>
            {c} {money(b.original, c)}
          </dd>
        </div>
        <div>
          <dt>{t("当前已核销", "Applied now")}</dt>
          <dd>{money(b.paid, c)}</dd>
        </div>
        <div>
          <dt>{t("累计更正", "Credits")}</dt>
          <dd>{money(b.credit, c)}</dd>
        </div>
        <div>
          <dt>{t("当前未结", "Open now")}</dt>
          <dd>
            {b.settled ? t("已结清", "Settled") + " · " : ""}
            {money(b.balance, c)}
          </dd>
        </div>
        {b.account && (
          <div>
            <dt>{t("整户未结", "Account open")}</dt>
            <dd>{money(b.account, c)}</dd>
          </div>
        )}
      </dl>
      {b.promise && <PromiseStatus p={b.promise} c={c} />}
    </div>
  )
}

function Comparisons({ data }: { data: LedgerView }) {
  const { t } = useLang()
  const h = data.history,
    ar = h.kind === "on_time"
  return (
    <Card
      title={
        <>
          <History size={16} />
          {t("同户历史", "Prior bills")}
        </>
      }
    >
      <div className="ledger-history">
        <span>
          {ar
            ? t("到期日内收齐比例", "In full by due date")
            : t("预估偏差绝对值中位数", "Median absolute variance")}
        </span>
        <strong>{h.metric !== null ? h.metric + "%" : t("样本不足", "Limited history")}</strong>
        <small>
          {ar
            ? t("按期收齐", "Received on time") + " " + h.on_time + " / " + h.count
            : t("本单偏差", "Current variance") +
              " " +
              (h.current ? h.current + "%" : "—") +
              " · n=" +
              h.count}
        </small>
        <p className="hint">
          {t(
            "同单位同币种，近一年已到期的有效账单，最多取 40 张，至少 5 张才显示比较值。",
            "Up to 40 eligible bills due in the past year for this party and currency. At least 5 needed.",
          )}{" "}
          {ar
            ? t(
                "不计抵扣账单，冲回后重新计算。",
                "Excludes bills with offsets. Reversals are reflected.",
              )
            : t(
                "按相同费用名称组合比较，不能替代审批。",
                "Same set of charge items. Approval is still required.",
              )}
        </p>
        {h.examples.length > 0 && (
          <details>
            <summary>{t("查看依据", "Source bills")}</summary>
            {h.examples.map((r) => (
              <Link key={r.id} className="link" to={"/bills/" + r.id}>
                <span>
                  {r.number} · {r.due}
                </span>
                <span>
                  {ar
                    ? r.value
                      ? t("按期收齐", "On time")
                      : t("未按期收齐", "Not in full")
                    : r.value + "%"}
                </span>
              </Link>
            ))}
          </details>
        )}
      </div>
    </Card>
  )
}

function Ledger({ data, live }: { data: LedgerView; live: boolean }) {
  const { t, lang } = useLang()
  const { bill: b, account: a } = data
  const code = b.currency,
    posted = ["issued", "held", "adjusting"].includes(b.state)
  const draft = live && a?.draft?.[lang]
  return (
    <>
      <Card
        title={
          <>
            <Scale size={16} />
            {t("研判依据", "Decision evidence")}
          </>
        }
      >
        <div className="ledger-explain">
          <strong>{nameOf(t, explanations, data.block)}</strong>
          {data.gateway && (
            <section className="ledger-gateway">
              <Link className="link" to={data.gateway.to}>
                {t("核对分润", "Review allocation")} · {data.gateway.number} <ArrowUpRight size={14} />
              </Link>
              <p>
                {t("同方未结", "Same party")} · {t("应收", "AR")} {code} {money(data.gateway.ar, code)} ·{" "}
                {t("应付", "AP")} {code} {money(data.gateway.ap, code)}
              </p>
              {data.gateway.pending && (
                <p>
                  {t("待核差额，未入账", "Pending, not posted")} · {data.gateway.pending.number} ·{" "}
                  {side(data.gateway.pending.side, t)} {money(data.gateway.pending.amount, code)}
                </p>
              )}
              <details>
                <summary>
                  {t("查看该方凭据", "Party records")} · {data.gateway.lines.length}
                </summary>
                {data.gateway.lines.map((x) => (
                  <Link className="link" to={x.to} key={x.number}>
                    {x.number} · {side(x.side, t)} {money(x.open, code)} · {x.due}
                    {x.held ? " · " + t("暂停", "Held") : ""}
                  </Link>
                ))}
              </details>
            </section>
          )}
          {data.document && (
            <Link to={"/payables/" + data.document} className="link">
              {t("查看供应商原件", "View supplier source")} <ArrowUpRight size={14} />
            </Link>
          )}
          {data.reports.map((r, i) => (
            <Link key={i} to={"/receipts/" + r.id} className="link">
              {r.number} · {r.bill} · {t("待核到账", "Verify receipt")} {code} {money(r.amount, code)} ·{" "}
              {r.reference}
            </Link>
          ))}
          {data.statements.map((r) => (
            <Link key={r.id} to={"/statements/" + r.id} className="link">
              {r.number} · {t("对账差异", "Statement dispute")}
            </Link>
          ))}
          {data.advances.map((r) => (
            <Link key={r.id} to={"/funds/" + r.id} className="link">
              {r.number} · {r.shipment} ·{" "}
              {r.pending_refund ? t("待退回", "Refund pending") : t("预款余额", "Advance balance")}{" "}
              {code} {money(r.remaining, code)}
            </Link>
          ))}
          {data.reserved.map((r) => (
            <Link key={r.charge} to={"/funds/" + r.id} className="link">
              {r.number} · {r.charge} · {t("已占用", "Reserved")} {code} {money(r.amount, code)}
            </Link>
          ))}
        </div>
        <div className="ledger-sums">
          {[
            [t("预估", "Estimate"), b.estimate],
            [posted ? t("实开", "Issued") : t("单据金额", "Face"), b.amount],
            [t("差额", "Variance"), b.variance],
            [t("更正", "Credits"), b.credit],
            [t("已核销", "Applied"), b.paid],
            [t("未结", "Remaining"), b.balance],
          ].map(([k, v]) => (
            <div key={k}>
              <span>{k}</span>
              <strong>{money(v, code)}</strong>
            </div>
          ))}
        </div>
        <details className="ledger-lines" open={data.lines.length <= 4}>
          <summary>
            {t("费用依据", "Charge evidence")} · {b.jobs} {t("票", "jobs")} · {b.items}{" "}
            {t("行", "lines")}
          </summary>
          {data.lines.map((r) => (
            <div key={r.charge}>
              <div>
                <Link className="link" to={"/charges/" + r.charge}>
                  {r.number} · {r.item}
                </Link>
                <Link className="link" to={"/shipments/" + r.job_id}>
                  {r.job}
                </Link>
              </div>
              <div>
                <span>
                  {t("预估", "Estimate")} {money(r.estimate, code)} → {money(r.amount, code)}
                </span>
                <span>
                  {t("未结", "Open")} {money(r.balance, code)}
                </span>
              </div>
            </div>
          ))}
        </details>
      </Card>
      {a && (
        <Card
          title={
            <>
              <Landmark size={16} />
              {t("整户应收", "Account receivables")} · {code}
            </>
          }
          actions={
            <Link className="link" to={a.to}>
              {t("跟进记录", "History")} <ArrowUpRight size={14} />
            </Link>
          }
        >
          <div className="ledger-sums">
            {[
              [t("整户余额", "Outstanding"), a.balance],
              [t("其中暂停", "On hold"), a.held],
              [t("可催金额", "Collectible"), a.collectible],
            ].map(([k, v]) => (
              <div key={k}>
                <span>{k}</span>
                <strong>{money(v, code)}</strong>
              </div>
            ))}
          </div>
          {a.promise && <PromiseStatus p={a.promise} c={code} />}
          <p className="hint">
            {a.owner_name || t("待分派", "Unassigned")} · {t("约定下次跟进", "Next check")}{" "}
            {a.follow_on || "—"}
          </p>
          {draft && (
            <details className="ledger-message">
              <summary>{t("核对催收草稿", "Review collection draft")}</summary>
              <div className="prose">{draft}</div>
              <Copy value={draft} />
            </details>
          )}
        </Card>
      )}
    </>
  )
}

export function BillDecision({
  row,
  review,
}: {
  row: Brief
  review: (action: "useful" | "change") => void
}) {
  const { workspace } = useApp(),
    { t } = useLang()
  const can = finance.includes(workspace.role)
  const check = useImpact(row, can)
  const data = row.brief as unknown as LedgerView
  const b = data.bill
  const valid =
    check.data?.status === "current" &&
    check.data.version === row.version &&
    !check.loading &&
    row.assignment.can_act &&
    row.state === "review"
  return (
    <div className="workbench brief-inspect bill-plan">
      <div className="stack">
        <section className="plan-result">
          <div className="plan-mark">
            <Receipt size={17} />
            {t("账单研判", "Bill review")} · {side(b.direction, t)}
          </div>
          <div className="plan-goal">
            <h2>{b.party}</h2>
            <span>
              {b.currency} {money(b.balance, b.currency)}
            </span>
          </div>
          <p>
            {b.reference} · {states(t)[b.state]} · {t("到期", "Due")} {b.due_on}
          </p>
        </section>
        <ChangeCheck row={row} check={check} />
        <Handover row={row} />
        {row.state === "done" && (
          <>
            <OutcomeCard id={row.id} version={row.version} />
            {can && !row.outcome && (
              <div className="actions">
                <button className="btn" onClick={() => review("useful")}>
                  {t("建议有效", "Useful")}
                </button>
                <button className="btn" onClick={() => review("change")}>
                  {t("需要改进", "Needs work")}
                </button>
              </div>
            )}
          </>
        )}
        <Ledger data={data} live={valid} />
        <Choices row={row} data={data} can={valid} />
      </div>
      <div className="stack">
        <Card title={t("本次判断", "Decision record")}>
          <DetailList
            items={[
              [
                t("原始账单", "Source bill"),
                <Link className="link" to={"/bills/" + b.id}>
                  {b.number} <ArrowUpRight size={14} />
                </Link>,
              ],
              [t("形成时间", "Prepared"), timestamp(row.created_at)],
              [t("经办人", "Prepared by"), row.author],
              [t("执行人", "Applied by"), row.reviewer || "—"],
              [t("处理原因", "Reason"), row.rationale || "—"],
              [t("复核日期", "As of"), row.brief.day],
              [t("反馈", "Feedback"), row.feedback || "—"],
            ]}
          />
          <div className="actions">
            {row.previous && (
              <Link className="link" to={"/studio/" + row.previous}>
                {t("查看原方案", "Original")}
              </Link>
            )}
            {row.replacement_id && (
              <Link className="link" to={"/studio/" + row.replacement_id}>
                {row.state === "done" ? t("查看后续方案", "Next plan") : t("查看修订版", "Revision")}
              </Link>
            )}
          </div>
        </Card>
        <Comparisons data={data} />
      </div>
    </div>
  )
}
