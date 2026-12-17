// SPDX-FileCopyrightText: 2026 yangbobo2021
import { DutyBadge } from "../ownership/badge"
import { ApprovalImpact, MarginImpact, type Impact } from "./impact"
import { RelatedPlans } from "../outcomes/related"
import { useState } from "react"
import { Handover, Contacts, events } from "./contact"
import { Cash } from "./cash"
import { Correct, Credits, CreditPaper } from "./credit"
import type { Contact } from "./data"
import { Link, useSearchParams } from "react-router-dom"
import { ArrowRight, CheckCircle2, FilePenLine, Printer } from "lucide-react"
import { queryString, useApp, useLang, useQuery } from "../api"
import { finance, money, timestamp, type T } from "../labels"
import { DetailList, Flag, FormFooter, Heading, Load, Modal, useSubmit } from "../ui"
import { amount, side, type Bill } from "./data"
import { Tag } from "./tag"
import { FinancialDelivery } from "./portal"
import { OriginalBill, type InvoiceCopy } from "../client/invoicecopy"
import { usePaperLanguage } from "../paper-language"
import { Paper } from "./paper"
import { Prepare } from "../studio"
import type { Page } from "../types"
import type { BriefRow } from "../decisions"

function labels(t: T) {
  return {
    submit: t("送交复核", "Submit for review"),
    approve: t("复核并入账", "Approve & post"),
    reject: t("退回修改", "Return for revision"),
    cancel: t("撤销草稿", "Cancel draft"),
  }
}
type Action = keyof ReturnType<typeof labels>

type Decision = { action: Action; comparison?: Impact }

function Vote({ bill: b, action, comparison, close }: Decision & { bill: Bill; close: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp()
  const label = labels(t)[action]
  const vote = useSubmit(async (form, key) => {
    await api("bills/" + b.id + "/" + action, {
      data: { ...Object.fromEntries(form), comparison: comparison?.proof },
      key,
      version: b.version,
    })
    notice(t("已完成", "Completed") + " · " + label)
    refresh()
    close()
  })
  return (
    <Modal title={label} close={close} locked={vote.busy}>
      <form onSubmit={vote.run}>
        <div className="card-body stack">
          <div>
            <b>{b.party}</b>
            <p>
              {side(b.direction, t)} · {b.number} · {amount(b.amount, b.currency)}
            </p>
          </div>
          {comparison && <ApprovalImpact data={comparison} />}
          {action === "approve" && (
            <Flag>
              {t(
                "批准后将按本版含税金额逐项登记，费用计入未结余额。",
                "This posts every gross line to the open account balance.",
              )}
            </Flag>
          )}
          {action === "submit" && (
            <Flag>
              {t(
                "送审后由另一位财务或主管对照原始凭据复核。",
                "A different accountant or manager will verify these charges.",
              )}
            </Flag>
          )}
          {action === "cancel" && (
            <Flag danger>
              {t(
                "所选费用将释放，历史草稿保留。",
                "All reserved charges will be released. Prior drafts are retained.",
              )}
            </Flag>
          )}
          {["cancel", "reject"].includes(action) && (
            <label>
              {t("原因", "Reason")}
              <textarea name="reason" rows={3} maxLength={300} required />
            </label>
          )}
        </div>
        <FormFooter
          busy={vote.busy}
          error={vote.error}
          close={close}
          submit={label}
          danger={action === "cancel"}
        />
      </form>
    </Modal>
  )
}

function Sections({ bill: b }: { bill: Bill }) {
  const { t } = useLang()
  const transactions = b.lines.flatMap((l) => l.payments.map((p) => ({ ...p, charge: l.number })))
  return (
    <>
      <section className="card">
        <div className="card-header">
          <h2>
            {t("费用组成", "Charges")}{" "}
            <small>
              {b.jobs} {t("票", "jobs")} · {b.items} {t("项", "lines")}
            </small>
          </h2>
          <small>
            {t("原币", "Currency")} · {b.currency}
          </small>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {[
                  t("单票 / 运输单号", "Job / Document"),
                  t("费用", "Charge"),
                  t("预估", "Estimate"),
                  t("差额", "Variance"),
                  t("内含税", "Tax"),
                  t("含税金额", "Gross"),
                  t("未结", "Open"),
                ].map((h, i) => (
                  <th className={i > 1 ? "numeric" : ""} key={h}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {b.lines.map((l) => (
                <tr key={l.charge}>
                  <td>
                    <Link className="link" to={"/shipments/" + l.shipment.id + "?tab=charges"}>
                      {l.shipment.number}
                    </Link>
                    <small>
                      {l.shipment.origin} → {l.shipment.destination}
                    </small>
                    {(l.shipment.master || l.shipment.house) && (
                      <small>{[l.shipment.master, l.shipment.house].filter(Boolean).join(" / ")}</small>
                    )}
                  </td>
                  <td>
                    <Link className="link" to={"/charges/" + l.charge}>
                      {l.number}
                    </Link>{" "}
                    · {l.item}
                    {!!l.note && <small>{l.note}</small>}
                    {!!l.reason && (
                      <small className="bill-delta">
                        {t("调整", "Change")} · {l.reason}
                      </small>
                    )}
                  </td>
                  <td className="numeric">{money(l.estimate, b.currency)}</td>
                  <td className={"numeric " + (Number(l.variance) ? "bill-delta" : "")}>
                    {money(l.variance, b.currency)}
                  </td>
                  <td className="numeric">{money(l.tax, b.currency)}</td>
                  <td className="numeric strong">
                    {money(l.amount, b.currency)}
                    {Number(l.credit) > 0 && <small>−{money(l.credit, b.currency)}</small>}
                  </td>
                  <td className="numeric">{b.approved_at ? money(l.balance, b.currency) : "—"}</td>
                </tr>
              ))}
              <tr className="aggregate">
                <td colSpan={2}>{t("合计", "Total")}</td>
                {[b.estimate, b.variance, b.tax, b.amount, b.balance].map((v, i) => (
                  <td key={i} className="numeric">
                    {i === 4 && !b.approved_at ? "—" : money(v, b.currency)}
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      {!!transactions.length && (
        <section className="card">
          <div className="card-header">
            <h2>{t("核销记录", "Settlement history")}</h2>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("日期", "Date")}</th>
                  <th>{t("流水凭据", "Bank reference")}</th>
                  <th>{t("费用", "Charge")}</th>
                  <th>{t("状态", "Status")}</th>
                  <th className="numeric">{t("金额", "Amount")}</th>
                </tr>
              </thead>
              <tbody>
                {transactions.map((p) => (
                  <tr key={p.id}>
                    <td>{p.paid_on}</td>
                    <td>
                      {p.remittance ? (
                        <Link className="link" to={"/remittances/" + p.remittance}>
                          {p.reference}
                        </Link>
                      ) : (
                        p.reference
                      )}
                    </td>
                    <td>{p.charge}</td>
                    <td>
                      {p.reversed_reason
                        ? t("已冲销", "Reversed") + " · " + p.reversed_reason
                        : t("有效", "Active")}
                    </td>
                    <td className="numeric">
                      {amount(p.amount, b.currency)}
                      {p.bank_share && (
                        <small>
                          {t("银行分摊", "Bank share")} ·{" "}
                          {amount(p.bank_share.amount, p.bank_share.currency)}
                        </small>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <section className="card card-body">
        <DetailList
          items={[
            [t("业务主体", "Office"), b.office.name],
            [t("对方税号", "Party tax ID"), b.tax_id || "—"],
            [t("对方地址", "Address"), b.address || "—"],
            [t("制单人", "Prepared by"), b.preparer],
            [t("送审时间", "Submitted"), b.submitted_at ? timestamp(b.submitted_at) : "—"],
            [t("复核人", "Reviewed by"), b.reviewer || "—"],
            [t("内部凭据", "Evidence"), b.evidence || "—"],
            [t("账单附注", "Bill notes"), b.memo || "—"],
            [t("入账时间", "Posted"), b.approved_at ? timestamp(b.approved_at) : "—"],
          ]}
        />
      </section>
    </>
  )
}

export function BillDetails({ bill: live, updating }: { bill: Bill; updating: boolean }) {
  const { t } = useLang(),
    { user, workspace } = useApp()
  const [edition, change] = useState(live.edition)
  const [decision, vote] = useState<Decision>()
  const [params] = useSearchParams()
  const [cash, apply] = useState<"request" | "cash">()
  const [contact, set] = useState<Contact["event"]>()
  const [correct, request] = useState(false)
  const earlier = edition !== live.edition
  const history = useQuery<Bill>(earlier ? "bills/" + live.id + "/edition?number=" + edition : null)
  const b = earlier ? history.data : live
  const editor = finance.includes(workspace.role) && !earlier
  const pending = useQuery<Page<BriefRow>>(editor ? "briefs?state=review&bill=" + live.id : null)
  const proposal = pending.data?.results[0]
  const self = live.preparer === user.username
  const draft = ["draft", "returned"].includes(live.state)
  const review = live.state === "review"
  const url = "/bills/" + live.id
  const c = live.currency
  const credit = live.credits.find(
    (x) => String(x.id) === params.get("credit") && x.state === "approved",
  )
  const comparing =
    !updating &&
    !credit &&
    !earlier &&
    (editor || workspace.role === "auditor") &&
    !["void", "cancelled"].includes(live.state)
  const impact = useQuery<Impact>(
    comparing ? "bills/" + live.id + "/impact?version=" + live.version : null,
  )
  const paper = usePaperLanguage((credit || live).number, true)
  if (credit)
    return (
      <>
        <div className="noprint">
          <Heading
            title={credit.number}
            back={url}
            actions={
              <>
                {paper.selector}
                <button className="btn primary" onClick={() => window.print()}>
                  <Printer size={16} />
                  {t("打印更正单", "Print credit")}
                </button>
              </>
            }
          />
        </div>
        <CreditPaper b={live} x={credit} language={paper.value} />
      </>
    )
  const account = "/aging?" + queryString({ party: live.party, currency: c, direction: live.direction })
  function actionButton(kind: Action, primary = false) {
    return (
      <button
        type="button"
        className={primary ? "btn primary" : "btn"}
        disabled={kind === "approve" && (impact.loading || !impact.data)}
        onClick={() => vote({ action: kind, comparison: kind === "approve" ? impact.data : undefined })}
      >
        {primary && <CheckCircle2 size={16} />}
        {labels(t)[kind]}
      </button>
    )
  }
  return (
    <>
      <div className="bill-page noprint">
        <Heading
          back="/bills"
          title={
            <>
              {live.number}
              {b && <Tag bill={b} />}
            </>
          }
          subtitle={
            <>
              {side(live.direction, t)} · {live.party}
              {live.run && (
                <>
                  {" "}
                  ·{" "}
                  <Link to={"/bill-runs/" + live.run.id} className="link">
                    {t("制单批次", "Run")} {live.run.number}
                  </Link>
                </>
              )}
              <select
                aria-label={t("账单版本", "Bill edition")}
                value={edition}
                onChange={(e) => change(Number(e.target.value))}
              >
                <option value={live.edition}>
                  V{live.edition} · {t("当前", "Current")}
                </option>
                {live.history.map((h) => (
                  <option value={h.edition} key={h.edition}>
                    V{h.edition} · {timestamp(h.at)}
                  </option>
                ))}
              </select>
            </>
          }
          actions={
            <>
              {editor &&
                live.approved_at &&
                (proposal ? (
                  <Link className="btn ai" to={"/studio/" + proposal.id}>
                    {t("查看账单方案", "View bill plan")}
                  </Link>
                ) : (
                  !pending.loading && <Prepare input={{ bill: live.id }} />
                ))}
              {b && paper.selector}
              {b && (
                <button type="button" className="btn" onClick={() => window.print()}>
                  <Printer size={16} />
                  {b.approved_at ? t("打印账单", "Print bill") : t("打印核对稿", "Print draft")}
                </button>
              )}
              {editor && live.approved_at && live.direction === "AR" && (
                <FinancialDelivery<InvoiceCopy>
                  path={"bills/" + live.id + "/portal"}
                  title={t("门户交付", "Customer portal")}
                  published={t("已发布账单", "Invoice released")}
                  paper={(body) => <OriginalBill body={body} />}
                >
                  <label>
                    {t("客户异议跟进天数", "Days to follow up a dispute")}
                    <input
                      type="number"
                      min={1}
                      max={365}
                      name="response_days"
                      defaultValue={3}
                      required
                    />
                  </label>
                  <small>
                    {t(
                      "从提出异议当日算起，按自然日提醒发布人。客户还会看到后续更正和核销金额。",
                      "Count calendar days after submission. You will receive a reminder. Customers can see future credits and allocations.",
                    )}
                  </small>
                </FinancialDelivery>
              )}
              {editor && (draft || (review && self)) && actionButton("cancel")}
              {editor && draft && !live.source && (
                <Link className="btn" to={url + "/edit"}>
                  <FilePenLine size={16} />
                  {t("修订账单", "Edit bill")}
                </Link>
              )}
              {editor && live.state === "draft" && self && actionButton("submit", true)}
              {editor && review && !self && (
                <>
                  {actionButton("reject")}
                  {actionButton("approve", true)}
                </>
              )}
              {!earlier && live.state === "issued" && Number(live.balance) > 0 && (
                <Link className="btn primary" to={account}>
                  {t("对账与核销", "Reconcile")}
                  <ArrowRight size={16} />
                </Link>
              )}
            </>
          }
        />
        {!earlier && live.responsibility && (
          <div className="card duty-strip noprint">
            <DutyBadge value={live.responsibility} />
          </div>
        )}
        {!b ? (
          <Load {...history} />
        ) : (
          <div className="stack">
            {earlier && <Flag>{t("此为历史版本，不能操作。", "Historical edition, read only.")}</Flag>}
            {b.reason && <Flag danger>{b.reason}</Flag>}
            {!earlier && live.gateway && (
              <div className="bill-cart">
                <span>
                  <strong>
                    {live.gateway.adjustment
                      ? t("代理结算差额", "Agent adjustment")
                      : t("分方结算", "Gateway billing")}
                  </strong>
                  {" · "}
                  {live.state === "adjusting"
                    ? t(
                        "本批冲销已提交。请在分润记录中一并复核。",
                        "The reversal is pending. Review the entire batch in Hub clearing.",
                      )
                    : t(
                        "金额来自已复核的分润，调整和冲销由原结算统一办理。",
                        "The approved allocation sets the amount. Adjustments and reversals are managed in Hub clearing.",
                      )}
                </span>
                {live.gateway.link && (
                  <Link className="btn" to={live.gateway.link}>
                    {t("核对分润", "Review allocation")} · {live.gateway.number} <ArrowRight size={14} />
                  </Link>
                )}
              </div>
            )}
            {!earlier && live.source && (editor || workspace.role === "auditor") && (
              <div className="bill-cart">
                <span>
                  {live.state === "returned"
                    ? t(
                        "退回后请先撤销草稿，再从原件重新核对。",
                        "Cancel this returned draft before matching the original again.",
                      )
                    : t(
                        "来自供应商原件，请核对原始依据和匹配差异。",
                        "Check the original and any matching differences.",
                      )}
                </span>
                <Link className="btn" to={"/payables/" + live.source}>
                  {t("核对供应商原件", "Review source")} <ArrowRight size={14} />
                </Link>
              </div>
            )}
            {!earlier && review && self && (
              <Flag>
                {t(
                  "等待另一位财务或主管复核，尚未计入未结余额。",
                  "Awaiting independent approval before posting.",
                )}
              </Flag>
            )}
            {!earlier && editor && draft && !self && (
              <Flag>{t("接手时请先修订并保存本单。", "Save a revision to take over as preparer.")}</Flag>
            )}
            {!earlier &&
              b.approved_at &&
              b.direction === "AR" &&
              (editor || workspace.role === "auditor") && (
                <Link className="link" to={"/receipts?view=all&bill=" + b.id}>
                  {t("关联付款通知", "Related payment notices")} ↗
                </Link>
              )}
            {b.direction === "AP" && (editor || workspace.role === "auditor") && (
              <Link className="link" to={"/funds?bill=" + b.id}>
                {t("关联付款申请", "Payment requests")} ↗
              </Link>
            )}
            <section className="card bill-facts">
              {[
                [t("账单号", "Document"), b.reference || "—", b.issue_on],
                [t("价税合计", "Gross"), amount(b.amount, c), t("未税", "Net") + " " + money(b.net, c)],
                [
                  t("已核销", "Settled"),
                  b.approved_at ? money(b.paid, c) : "—",
                  t("内含税", "Included tax") + " " + money(b.tax, c),
                ],
                [
                  t("未结余额", "Balance"),
                  b.approved_at ? amount(b.balance, c) : "—",
                  t("到期", "Due") + " " + b.due_on,
                ],
              ].map(([k, v, w]) => (
                <div key={k}>
                  <span>{k}</span>
                  <b>{v}</b>
                  <small>{w}</small>
                </div>
              ))}
            </section>
            {!earlier && b.approved_at && (
              <>
                {editor && ["issued", "held"].includes(b.state) && (
                  <div className="bill-actions">
                    <button className="btn" onClick={() => set("delivered")}>
                      {events(t).delivered}
                    </button>
                    {b.state === "held" ? (
                      <button className="btn" onClick={() => set("resolved")}>
                        {events(t).resolved}
                      </button>
                    ) : (
                      Number(b.balance) > 0 && (
                        <button className="btn" onClick={() => set("disputed")}>
                          {events(t).disputed}
                        </button>
                      )
                    )}
                    {!live.gateway && Number(b.balance) > 0 && (
                      <button className="btn" onClick={() => request(true)}>
                        {t("申请更正", "Request credit")}
                      </button>
                    )}
                    {b.state === "issued" && Number(b.balance) > 0 && (
                      <>
                        {b.direction === "AP" && (
                          <button className="btn primary" onClick={() => apply("request")}>
                            {t("申请付款", "Request payment")}
                          </button>
                        )}
                        {!(b.direction === "AP" && workspace.payment_review) && (
                          <button
                            className={b.direction === "AP" ? "btn" : "btn primary"}
                            onClick={() => apply("cash")}
                          >
                            {t("按账单核销", "Apply payment by bill")}
                          </button>
                        )}
                      </>
                    )}
                  </div>
                )}
                {b.state === "held" && (
                  <Flag danger>
                    {t("异议处理中，暂停核销。", "Payments are on hold during a dispute.")}
                  </Flag>
                )}
                {b.state === "adjusting" && (
                  <Flag>
                    {t("更正待复核，暂停核销。", "Awaiting credit review. Settlement is on hold.")}
                  </Flag>
                )}
                {Number(b.credit) > 0 && (
                  <Flag>
                    {t("原账单已冲减", "Credit applied")} {amount(b.credit, c)} ·{" "}
                    {t("调整后合计", "Revised total")} {amount(b.current, c)}
                  </Flag>
                )}
                {b.state === "adjusting" && <Credits bill={b} />}
              </>
            )}
            {!updating && !earlier && (editor || workspace.role === "auditor") && (
              <RelatedPlans kind="bills" row={live} />
            )}
            {comparing &&
              (impact.data ? (
                <MarginImpact data={impact.data} reload={impact.retry} busy={impact.loading} />
              ) : (
                <Load {...impact} />
              ))}
            <Sections bill={b} />
            {!earlier && b.state !== "adjusting" && <Credits bill={b} />}
            {!earlier && <Contacts bill={b} />}
            {cash && <Cash bills={[live]} request={cash === "request"} close={() => apply(undefined)} />}
            {contact && <Handover bill={live} event={contact} close={() => set(undefined)} />}
            {correct && <Correct bill={live} close={() => request(false)} />}
          </div>
        )}
      </div>
      {b && <Paper bill={b} language={paper.value} />}
      {decision && <Vote bill={live} {...decision} close={() => vote(undefined)} />}
    </>
  )
}
