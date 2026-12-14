// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { ReactNode } from "react"
import { Link } from "react-router-dom"
import { ArrowUpRight, CheckCircle2, Info } from "lucide-react"
import { RunResult } from "../prebill/result"
import { BillResult } from "./bills"
import { useLang } from "../api"
import { states, stages, money, timestamp, type T } from "../labels"
import { nameOf } from "../movement"
import { decisionName } from "../sales/communication"
import { differences, decisions, type Outcome } from "./data"

function Line({ title, value, alert = false }: { title: string; value?: ReactNode; alert?: boolean }) {
  return (
    <div>
      <dt>{title}</dt>
      <dd className={alert ? "negative" : ""}>{value || "—"}</dd>
    </div>
  )
}

function delta(t: T, n: number | null) {
  return n == null
    ? "—"
    : n === 0
      ? t("当天", "On date")
      : n < 0
        ? t("提前 " + -n + " 天", -n + " days early")
        : t("晚 " + n + " 天", n + " days late")
}
function CostBreakdown({ fees }: { fees: NonNullable<Outcome["money"]> }) {
  const { t } = useLang()
  return (
    <details className="effect-money">
      <summary>
        {t("核对收付与毛利", "Balances and margin")} · {fees.rows.length}
        <span>
          {fees.settled === null
            ? t("无费用记录", "No charges")
            : fees.settled
              ? t("已结清", "Settled")
              : t("仍有预估或未清", "Estimates or open items")}
        </span>
      </summary>
      {Object.entries(fees.currencies).map(([code, v]) => (
        <div className="effect-account" key={code}>
          <div className="effect-price">
            <b>{code}</b>
            <strong>
              {t("当前毛利", "Current margin")} · {money(v.margin, code)}
            </strong>
          </div>
          <table>
            <thead>
              <tr>
                <th>{t("金额", "Amount")}</th>
                <th>{t("应收", "Receivable")}</th>
                <th>{t("应付", "Payable")}</th>
              </tr>
            </thead>
            <tbody>
              {[
                ["estimated", t("待开账", "Estimate")],
                ["billed", t("已开账", "Billed")],
                ["tax", t("其中税额", "Included tax")],
                ["open", t("未清", "Open")],
                ["overdue", t("其中逾期", "Past due")],
              ].map(([k, label]) => (
                <tr key={k}>
                  <th scope="row">{label}</th>
                  {["ar", "ap"].map((side) => (
                    <td key={side}>{money(v[k + "_" + side], code)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {!!fees.rows.length && (
        <>
          <p className="hint">
            {t(
              "毛利含预估，剔除税额及代收代付。收付金额含税，分币种核对。",
              "Margin includes estimates and excludes tax and pass-through charges. Balances include tax. No currency conversion.",
            )}
          </p>
          <div className="effect-refs">
            {fees.rows.map((f) => (
              <Link key={f.id} to={"/charges/" + f.id}>
                <span>
                  {f.number} · {f.direction}
                  {f.pass_through && " · " + t("代收代付", "Pass-through")}
                </span>
                <b>
                  {t(...states[f.state])} · {f.currency} {money(f.balance ?? f.amount, f.currency)}
                </b>
                <ArrowUpRight size={14} />
              </Link>
            ))}
          </div>
        </>
      )}
    </details>
  )
}

function ProfitCheck({ row, job }: { row: NonNullable<Outcome["margin"]>; job?: number }) {
  const { t } = useLang()
  const amount = (n: string | null) => (n == null ? "—" : money(n, row.currency))
  return (
    <dl className="effect-profit">
      <Line
        title={t("毛利复核", "Margin review")}
        value={
          job ? (
            <Link className="link" to={"/shipments/" + job + "?tab=results&currency=" + row.currency}>
              {row.currency} · {t("核对当前毛利", "Check current profit")}
              <ArrowUpRight size={14} />
            </Link>
          ) : (
            row.currency
          )
        }
      />
      <Line
        title={t("交办时 / 当前", "At approval / now")}
        value={amount(row.prior) + " / " + amount(row.current)}
      />
      {row.active == null ? (
        <Line title={t("可比性", "Comparison")} value={t("当前无可比数据", "No comparable data")} />
      ) : (
        <>
          <Line
            title={t("交办后变化", "Change since approval")}
            value={amount(row.change)}
            alert={Number(row.change) < 0}
          />
          {row.quoted != null && (
            <Line
              title={t("当前较报价", "Now vs quote")}
              value={amount(row.difference)}
              alert={Number(row.difference) < 0}
            />
          )}
        </>
      )}
    </dl>
  )
}
export function Proof({ fact }: { fact: Outcome }) {
  const { t } = useLang()
  const { quote: q, task, source, job, money: fees } = fact
  const difference = q?.differences.map((k) => nameOf(t, differences, k)).join(" / ")
  return (
    <div className="effect-proof">
      <div className="effect-start">
        <b>{nameOf(t, decisions, fact.decision)}</b>
        <span>
          {t("经办反馈", "Feedback")} ·{" "}
          {fact.feedback
            ? fact.feedback === "useful"
              ? t("有效", "Useful")
              : t("待改进", "Needs work")
            : t("未评价", "None")}
        </span>
      </div>
      {fact.run && <RunResult result={fact.run} />}
      {fact.bill && <BillResult fact={fact.bill} />}
      {q && (
        <>
          <dl>
            <Line
              title={t("报价结果", "Quote status")}
              value={
                <Link to={"/quotes/" + q.id} className="link">
                  {q.number} · {t(...states[q.state])} <ArrowUpRight size={13} />
                </Link>
              }
            />
            <Line
              title={t("客户答复", "Response")}
              value={
                q.response
                  ? [decisionName(t, q.response), q.answered || q.issued].filter(Boolean).join(" · ")
                  : q.accepted
                    ? timestamp(q.accepted)
                    : t("暂无出具记录", "No release recorded")
              }
            />
            {q.successor && (
              <Line
                title={t("后继报价", "Replacement")}
                value={
                  <Link className="link" to={"/quotes/" + q.successor.id}>
                    {q.successor.number} <ArrowUpRight size={13} />
                  </Link>
                }
              />
            )}
            {q.original && (
              <Line
                title={t("原选择 · 售价", "Chosen offer · sell")}
                value={
                  q.original.carrier +
                  " · " +
                  q.original.currency +
                  " " +
                  money(q.original.sell, q.original.currency)
                }
              />
            )}
            <Line
              title={t("本版 · 售价", "This quote · sell")}
              value={
                q.carrier +
                " · " +
                Object.entries(q.current)
                  .map(([c, v]) => c + " " + money(v.sell, c))
                  .join(" / ")
              }
            />
            {difference && <Line title={t("已调整项目", "Adjusted")} value={difference} />}
          </dl>
          {q.successor && (
            <p className="hint">
              {t(
                "仅核对本次产生的报价。重报后的成交归属后继版本。",
                "Results are for this quote only. A replacement has its own conversion.",
              )}
            </p>
          )}
        </>
      )}
      {task && (
        <>
          <dl>
            <Line
              title={t("任务进度", "Task")}
              value={
                <Link to={"/tasks/" + task.id} className="link">
                  {task.number} ·{" "}
                  {task.withdrawn
                    ? t("已撤回", "Withdrawn")
                    : task.completed
                      ? timestamp(task.completed)
                      : task.overdue
                        ? t("已逾期", "Overdue")
                        : t("跟进中", "In progress")}
                </Link>
              }
            />
            {!task.withdrawn && (
              <Line
                title={t("处理时限", "Due")}
                value={[
                  task.due,
                  task.completed && task.on_time !== null
                    ? task.on_time
                      ? t("按期完成", "On time")
                      : t("逾期完成", "Completed late")
                    : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              />
            )}
            {source && (
              <Line
                title={t("对应委托", "Enquiry")}
                value={
                  <Link to={"/inbox/" + source.id} className="link">
                    {source.number} · {t(...states[source.state])}
                  </Link>
                }
              />
            )}
          </dl>
          {fact.margin && <ProfitCheck row={fact.margin} job={job?.id} />}
          {task.active != null && (
            <p className={"effect-match" + (task.active ? " watch" : "")}>
              {task.active ? <Info size={16} /> : <CheckCircle2 size={16} />}
              {task.active
                ? t("原问题仍触发跟进条件", "The original issue is still flagged")
                : t("原问题目前未触发跟进条件", "This issue is no longer flagged")}
            </p>
          )}
        </>
      )}
      {job && (
        <dl>
          <Line
            title={t("实际履约", "Shipment")}
            value={
              <Link to={"/shipments/" + job.id} className="link">
                {job.number} · {t(...(job.stage_label ?? stages[job.stage]))} <ArrowUpRight size={13} />
              </Link>
            }
          />
          {q?.original?.arrival && (
            <Line title={t("原方案预计到达", "Original estimate")} value={q.original.arrival} />
          )}
          {job.requested && (
            <Line title={t("客户要求到达", "Requested arrival")} value={job.requested} />
          )}
          {job.planned && <Line title={t("当前计划到达", "Latest estimate")} value={job.planned} />}
          <Line
            title={t("实际到达", "Actual arrival")}
            value={job.arrived || t("未登记", "No record")}
          />
          {job.delta != null && (
            <Line
              title={t("较客户要求", "Against request")}
              alert={job.delta > 0}
              value={delta(t, job.delta)}
            />
          )}
          {job.forecast_delta != null && (
            <Line
              title={t("较原方案", "Against estimate")}
              alert={job.forecast_delta > 0}
              value={delta(t, job.forecast_delta)}
            />
          )}
          {job.delivered && <Line title={t("实际签收", "Delivered")} value={job.delivered} />}
        </dl>
      )}
      {fees && <CostBreakdown fees={fees} />}
    </div>
  )
}
