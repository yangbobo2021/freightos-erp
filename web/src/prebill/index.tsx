// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ArrowUpRight, History, Sparkles } from "lucide-react"
import { queryString, useApp, useLang } from "../api"
import { finance, timestamp } from "../labels"
import type { Brief } from "../decisions"
import { amount } from "../billing/data"
import { text } from "../metrics/data"
import { Card } from "../panels"
import { DetailList } from "../ui"
import { OutcomeCard } from "../outcomes"
import { ChangeCheck, type useImpact } from "../outcomes/impact"
import { Handover } from "../outcomes/referrals"
import { Exceptions, methodName, Preparation } from "./review"
import type { Analysis } from "./data"
import "../billruns/runs.css"
import "./review.css"

function Explanation({ data: d }: { data: Analysis }) {
  const { t } = useLang()
  if (!d.accounts.length) return null
  return (
    <Card
      title={
        <>
          <History size={16} />
          {t("组单依据", "Grouping evidence")}
        </>
      }
    >
      <p className="ar-principle">
        {t("取近", "From the last")} {d.history.days}{" "}
        {t("天，每户同一账单地址、原币最近", "days, up to")} {d.history.cap}{" "}
        {t("张独立复核账单。至少", "reviewed bills per payer, address and currency. At least")}{" "}
        {d.history.minimum}{" "}
        {t(
          "张且至少八成为多票合开，才建议合开。其余按单票准备。",
          "bills and 80% consolidated are needed to suggest consolidation. Otherwise, keep jobs separate.",
        )}
      </p>
      {d.accounts.map((a, i) => {
        const h = a.history,
          combine = h.tendency === "account"
        return (
          <div className="ar-history" key={i}>
            <div>
              <b>{a.party}</b>
              <span>{a.currency}</span>
            </div>
            <p>{[a.code, a.site_label, a.address].filter(Boolean).join(" · ")}</p>
            <strong>
              {combine ? t("建议同户合开", "Combine by payer") : t("建议每票单开", "Separate jobs")}
            </strong>
            <p>
              {h.tendency === "insufficient"
                ? t("同户样本不足", "Limited history")
                : h.tendency === "mixed"
                  ? t("历史做法不一致", "Mixed history")
                  : t("同户历史", "Account history")}{" "}
              · {t("合开", "Combined")} {h.consolidated} / {h.count}
            </p>
            {!!h.count && (
              <>
                <p>
                  {t("入账间隔中位数", "Median to posting")}{" "}
                  {h.median_days == null ? "—" : h.median_days + " " + t("天", "days")} · n={h.timed}
                </p>
                <details>
                  <summary>{t("核对近期原单", "Recent evidence")}</summary>
                  {h.examples.map((v) => (
                    <Link
                      target="_blank"
                      rel="noreferrer"
                      className="link"
                      key={v.id}
                      to={"/bills/" + v.id}
                    >
                      {v.number} · {v.posted} · {v.jobs} {t("票", "jobs")}
                      <ArrowUpRight size={13} />
                    </Link>
                  ))}
                </details>
              </>
            )}
          </div>
        )
      })}
      <p className="ar-principle">
        {t(
          "按每张账单最早签收日至实际登记日计算，签收不全时不计时长。等待天数与客户欠款账龄分开。",
          "Time runs from each bill’s earliest delivery to posting, excluding incomplete deliveries. This is a billing delay, separate from payment aging.",
        )}
      </p>
    </Card>
  )
}

export function Prebill({
  row,
  check,
  review,
}: {
  row: Brief
  check: ReturnType<typeof useImpact>
  review: (op: "useful" | "change") => void
}) {
  const { t } = useLang(),
    { workspace } = useApp()
  const d = row.brief as unknown as Analysis
  const s = (row.inputs as unknown as { scope: Record<string, string> }).scope
  const link = "/analytics?" + queryString(s)
  const can = finance.includes(workspace.role)
  const current =
    can &&
    check.data?.status === "current" &&
    !check.loading &&
    check.data.version === row.version &&
    row.assignment.can_act
  const dates: Record<string, string> = {
    deliver: t("签收日", "Delivery"),
    created: t("预估录入日", "Charge created"),
    depart: t("出发日", "Departure"),
    arrive: t("到达日", "Arrival"),
    run: t("批次制单日", "Billing run"),
    issued: t("开账日", "Issue"),
  }
  return (
    <div className="workbench brief-inspect ar-decision">
      <div className="stack">
        <section className="plan-result">
          <div className="plan-mark">
            <Sparkles size={16} />
            {t("签收待开分析", "Delivered AR")} · {d.day}
          </div>
          <div className="plan-goal">
            {d.totals.length === 1 ? (
              <h2>{amount(d.totals[0].amount, d.totals[0].currency)}</h2>
            ) : d.totals.length ? (
              <h2>
                {d.items.length} {t("笔待开", "unbilled lines")}
              </h2>
            ) : (
              <h2>{t("暂无待开费用", "No unbilled charges")}</h2>
            )}
            {d.items.length > 0 && (
              <span>
                {t("最长等待", "Longest wait")} {d.items[0].days} {t("天", "days")}
              </span>
            )}
          </div>
          {d.totals.length > 1 && <p>{d.totals.map((v) => amount(v.amount, v.currency)).join("　")}</p>}
          <p>
            {t("可制单", "Ready")} {d.eligible} · {t("原账单处理中", "Already on bills")} {d.linked} ·{" "}
            {t("需核实", "Exceptions")} {d.blocked}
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
        {d.eligible > 0 && <Preparation row={row} data={d} active={!!current} />}
        <Exceptions data={d} />
      </div>
      <div className="stack">
        <Card
          title={t("分析范围", "Analysis scope")}
          actions={
            <Link to={link} className="link">
              {t("返回报表", "Open report")} <ArrowUpRight size={14} />
            </Link>
          }
        >
          <DetailList
            items={[
              [
                dates[s.by],
                <>
                  <span className="ar-date">{s.from_on}</span> –{" "}
                  <span className="ar-date">{s.through}</span>
                </>,
              ],
              ...(d.report.segment
                ? [[t("选中分组", "Selected group"), text(t, d.report.segment)] as [string, string]]
                : []),
              [t("待开 / 所选行", "Unbilled / selected"), d.items.length + " / " + d.report.selected],
              [t("报表待开金额", "Reported amount"), amount(d.report.amount, s.currency)],
              ...(d.report.sheet
                ? [[t("换算依据", "Valuation"), d.report.sheet.number] as [string, string]]
                : []),
              [t("报表核对值", "Fingerprint"), d.report.digest.slice(0, 12)],
            ]}
          />
          {d.report.sheet && (
            <p className="ar-principle">
              {t(
                "报表做了折算。制单沿用每笔费用的原币。",
                "The report is converted. Drafts use original currencies.",
              )}
            </p>
          )}
        </Card>
        <Explanation data={d} />
        <Card title={t("本次判断", "Decision record")}>
          <DetailList
            items={[
              [t("形成时间", "Proposed"), timestamp(row.created_at)],
              [t("经办人", "Prepared by"), row.author],
              [t("办理人", "Handled by"), row.reviewer || "—"],
              [t("组单方式", "Grouping"), row.action ? methodName(t, row.action) : "—"],
              [t("依据", "Basis"), row.rationale || "—"],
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
                {t("查看后续方案", "Next plan")}
              </Link>
            )}
          </div>
        </Card>
      </div>
    </div>
  )
}
