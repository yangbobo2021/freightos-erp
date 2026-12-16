// SPDX-FileCopyrightText: 2026 yangbobo2021
import { CrossPay } from "./billing/crosspay"
import { JobReference } from "./opening/prior"
import { RelatedPlans } from "./outcomes/related"
import { PaperLocale, usePaperLanguage } from "./paper-language"
import { Timing, CustomerContact, hold } from "./sales/communication"
import { Sources } from "./directory/picker"
import { Link, useNavigate } from "react-router-dom"
import { Check, ArrowRight, FileText, Mail, Undo2 } from "lucide-react"
import { useApp, useLang } from "./api"
import { modeLabel, nameOf, modes } from "./movement"
import { day, leads, sales, costStages, finance, money, timestamp } from "./labels"
import { Heading, Lane, DetailList, ObjectDetails, Flag, Status, Empty } from "./ui"
import { EditButton, Card, See, Copy, PrintButton, Sheet, type PanelProps } from "./panels"
import { WeightApplied, QuoteFigures, QuoteLines, clientLines, totalText } from "./prices"
import type { Quote, Charge } from "./types"

export function QuoteView({ row, run }: PanelProps<Quote>) {
  const paper = usePaperLanguage(row.number)
  const { members, workspace } = useApp(),
    { t } = useLang(),
    navigate = useNavigate()
  const route = "quotes/" + row.id + "/"
  const customer = row.customer_snapshot
  const lead = leads.includes(workspace.role),
    seller = sales.includes(workspace.role)
  const edit = !row.source_changed && (row.state === "draft" || row.state === "rejected")
  const approved = row.state === "won" || (row.state === "approved" && !hold(row))
  const expired = row.valid_until < day()
  const loss = Object.values(row.totals).some((item) => Number(item.margin) < 0)
  const review = (accept: boolean) =>
    run({
      title: accept ? t("批准报价", "Approve quote") : t("退回报价", "Return quote"),
      path: route + "review",
      version: row.version,
      values: { decision: accept ? "approved" : "rejected" },
      danger: !accept,
      inputs: [
        {
          key: "note",
          type: "area",
          label: accept ? t("审批意见", "Review note") : t("退回原因", "Reason"),
          optional: accept && !loss,
        },
      ],
      body: (
        <>
          <DetailList
            items={[
              [t("销售总额", "Total"), totalText(row.totals, "sell")],
              [t("预计毛利", "Margin"), totalText(row.totals, "margin")],
            ]}
          />
          {accept && loss && (
            <Flag danger>
              {t("当前报价低于成本，请说明原因。", "Below cost. Include the reason for approval.")}
            </Flag>
          )}
        </>
      ),
    })
  const draft = [
    t(
      (customer.contact || customer.name) + "，您好！",
      "Hello " + (customer.contact || customer.name) + ",",
    ),
    t("请查收运输报价 ", "Please find our freight quote ") + row.number,
    modeLabel(t, row),
    row.origin + " → " + row.destination + "  ·  " + row.carrier,
    row.quantity + " × " + row.equipment,
    ...clientLines(row, t).map(
      (line) =>
        line.title +
        " · " +
        line.basis +
        " · " +
        line.price +
        " × " +
        line.quantity +
        (line.floor ? " · " + line.floor + " " : " = ") +
        line.total,
    ),
    t("报价合计 ", "Quoted total ") + totalText(row.totals, "sell", true),
    t("报价有效期至 ", "Valid through ") + row.valid_until,
    ...(row.timing.estimated ? [t("预计到达 ", "Estimated arrival ") + row.timing.estimated] : []),
    ...(row.customer_terms ? [row.customer_terms] : []),
    t(
      "请回复确认。舱位和班期以承运人确认为准。",
      "Please reply to confirm. Schedule and space are subject to carrier confirmation.",
    ),
    workspace.name,
  ].join("\n")
  const actions = (
    <>
      {seller && !["won", "void"].includes(row.state) && (
        <button
          className="btn negative"
          onClick={() =>
            run({
              path: route + "void",
              version: row.version,
              title: t("作废报价", "Void quote"),
              danger: true,
              inputs: [{ key: "reason", type: "area" }],
            })
          }
        >
          {t("作废", "Void")}
        </button>
      )}
      {edit && <EditButton kind="quotes" row={row} />}
      {lead && !row.source_changed && row.state === "draft" && (
        <>
          <button className="btn" onClick={() => review(false)}>
            <Undo2 size={15} />
            {t("退回", "Return")}
          </button>
          {!expired && !hold(row) && (
            <button className="btn primary" onClick={() => review(true)}>
              <Check size={16} />
              {t("批准报价", "Approve quote")}
            </button>
          )}
        </>
      )}
      {approved && (
        <>
          {paper.selector}
          <PrintButton text={t("打印客户报价", "Print quote")} />
        </>
      )}
      {seller && row.exchange.release?.booking && (
        <Link className="btn primary" to={"/work/client-bookings/" + row.exchange.release.booking.id}>
          {t("查看订舱委托", "Booking request")} · {row.exchange.release.booking.number}
        </Link>
      )}
      {seller && approved && row.state === "approved" && !expired && !row.exchange.release?.booking && (
        <button
          className="btn primary"
          onClick={() =>
            run({
              title: t("确认成交并转单", "Confirm & convert"),
              path: route + "accept",
              values: { opportunity_version: row.opportunity?.version },
              version: row.version,
              inputs: [
                { key: "evidence", type: "area", label: t("客户确认凭据", "Customer confirmation") },
              ],
              body: (
                <Flag>
                  {t(
                    "将创建单票及应收、应付预估，带入委托附件并作废同一委托或销售机会的其他报价。",
                    "Create the shipment, estimates and documents. Other offers on this enquiry or opportunity will be voided.",
                  )}
                </Flag>
              ),
              onSuccess: (job) => navigate("/shipments/" + job.id),
            })
          }
        >
          {t("确认成交并转单", "Confirm & convert")}
          <ArrowRight size={15} />
        </button>
      )}
      {row.shipment_id && <See kind="shipments" id={row.shipment_id} />}
    </>
  )
  return (
    <>
      <div className="noprint">
        <Heading
          back="/quotes"
          title={
            <>
              {row.number}
              <Status value={row.state} />
            </>
          }
          subtitle={
            <>
              <See kind="customers" id={row.customer}>
                {customer.name}
              </See>{" "}
              · <Lane from={row.origin} to={row.destination} />
            </>
          }
          actions={actions}
        />
        <div className="stack">
          {seller && row.enquiry && (
            <div className="actions">
              <Link className="link" to={"/rfqs/" + row.enquiry}>
                {t("查看询价与采购依据", "Enquiry and sourcing evidence")} <ArrowRight size={14} />
              </Link>
              {row.sourcing && (
                <small>
                  {row.sourcing.number} · {row.sourcing.supplier} · {row.sourcing.service} ·{" "}
                  {row.sourcing.reason}
                </small>
              )}
            </div>
          )}
          <RelatedPlans kind="quotes" row={row} />
          {row.source_changed && row.state !== "void" && (
            <Flag danger>
              {t(
                "客户已补充原委托，这份报价暂停使用。请核对补件并作废旧报价。",
                "New evidence puts this quote on hold. Check the reply and void this quote.",
              )}{" "}
              <Link to={"/inbox/" + row.enquiry} className="link">
                {t("核对补件", "Check reply")} →
              </Link>
            </Flag>
          )}
          {!["won", "void"].includes(row.state) && expired && (
            <Flag danger>{t("报价已到期，不能转单。", "This quote has expired.")}</Flag>
          )}
          <div className="duo">
            <div className="stack">
              <Card
                title={
                  <>
                    <FileText size={17} />
                    {t("报价明细", "Quote details")}
                  </>
                }
              >
                <div className="stack">
                  {row.opportunity && (
                    <div>
                      <Link className="link" to={"/pipeline/" + row.opportunity.id}>
                        {row.opportunity.number} · {row.opportunity.title}
                      </Link>
                      {row.opportunity.commitment && (
                        <p>
                          {t("服务承诺", "Service commitments")} · {row.opportunity.commitment}
                        </p>
                      )}
                    </div>
                  )}
                  <QuoteFigures totals={row.totals} />
                  <Timing q={row} />
                  <Sources data={row.directory} />
                  {row.contract_snapshot?.quota && (
                    <Flag>
                      <Link className="link" to={"/work/quotas/" + row.contract_snapshot.quota}>
                        {row.contract_snapshot.number} · v{row.contract_snapshot.revision}
                      </Link>{" "}
                      · {t("预计用量", "Planned draw")} {row.contract_snapshot.amount} ·{" "}
                      {row.contract_snapshot.departure} → {row.contract_snapshot.arrival}
                    </Flag>
                  )}
                  <WeightApplied data={row.breakdown[0].rated} currency={row.currency} />
                  {!!row.surcharges.length && <QuoteLines row={row} />}
                  <ObjectDetails
                    data={row}
                    keys={[
                      "origin",
                      "destination",
                      "carrier",
                      "valid_until",
                      "mode",
                      "direction",
                      "category",
                      "basis",
                      "weight",
                      "volume",
                      "minimum_buy",
                      "minimum_sell",
                      "equipment",
                      "quantity",
                      "buy",
                      "sell",
                      "goods",
                      "ready_on",
                    ]}
                  />
                  <DetailList
                    items={[
                      [t("来源委托", "Enquiry"), <See kind="inbox" id={row.enquiry} />],
                      [
                        t("运价", "Rate"),
                        row.rate ? <See kind="rates" id={row.rate} /> : t("手动报价", "Manual"),
                      ],
                      [t("内部备注", "Internal notes"), row.notes],
                    ]}
                  />
                </div>
              </Card>
              <Card title={t("审批与成交", "Review & conversion")}>
                <DetailList
                  items={[
                    [t("审批人", "Reviewer"), members.find((m) => m.id === row.approved_by)?.name],
                    [t("审批时间", "Reviewed"), row.approved_at && timestamp(row.approved_at)],
                    [t("审批意见", "Note"), row.approval_note],
                    [t("客户确认", "Confirmation"), row.acceptance],
                  ]}
                />
              </Card>
            </div>
            <div className="stack">
              <CustomerContact q={row} />
              {!!Object.keys(row.cargo_snapshot).length && (
                <Card title={t("随成交转入的货物资料", "Reviewed cargo on conversion")}>
                  <ObjectDetails data={row.cargo_snapshot} keys={Object.keys(row.cargo_snapshot)} />
                </Card>
              )}
              <Card title={t("报价时的客户信息", "Customer at quote time")}>
                <ObjectDetails
                  data={customer}
                  keys={["name", "contact", "email", "address", "terms_days"]}
                />
              </Card>
              {approved ? (
                <Card
                  title={
                    <>
                      <Mail size={17} />
                      {t("客户邮件草稿", "Customer email draft")}
                    </>
                  }
                  actions={<Copy value={draft} />}
                >
                  <p className="prose">{draft}</p>
                </Card>
              ) : edit ? (
                <Flag>
                  {t(
                    "批准后可打印客户报价并复制邮件草稿。对外版本会隐藏成本和内部备注。",
                    "Approval unlocks the customer copy and email draft. Costs and internal notes stay private.",
                  )}
                </Flag>
              ) : null}
            </div>
          </div>
        </div>
      </div>
      {approved && (
        <PaperLocale language={paper.language}>
          <Sheet
            row={row}
            title={
              row.mode === "ocean"
                ? paper.text("海运报价单", "Ocean freight quotation")
                : nameOf(paper.text, modes, row.mode) + paper.text("报价单", " freight quotation")
            }
          >
            <ObjectDetails data={customer} keys={["name", "contact", "email", "address"]} />
            <hr />
            <ObjectDetails
              data={row}
              keys={[
                "origin",
                "destination",
                "carrier",
                "valid_until",
                "goods",
                "ready_on",
                "mode",
                "direction",
                "category",
                "weight",
                "volume",
                "equipment",
                "quantity",
              ]}
            />
            <Timing q={row} customer />
            <QuoteLines row={row} client />
            <div className="sheet-amount">
              {Object.entries(row.totals)
                .filter(([, r]) => Number(r.sell) > 0)
                .map(([code, r]) => (
                  <b key={code}>
                    {paper.text("报价合计", "Total")}　{code} {money(r.sell, code)}
                  </b>
                ))}
            </div>
            <p>
              {paper.text(
                "此报价仅包含所列费用，舱位和班期以承运人确认为准。",
                "Only listed fees are included. Space and schedule are subject to carrier confirmation.",
              )}
            </p>
          </Sheet>
        </PaperLocale>
      )}
      {!approved && (
        <p className="only-print">{t("此报价尚未批准或已作废。", "Quote unapproved or void.")}</p>
      )}
    </>
  )
}

export function ChargeView({ row, run }: PanelProps<Charge>) {
  const paper = usePaperLanguage(row.number)
  const { t } = useLang(),
    {
      workspace: { role, payment_review },
    } = useApp()
  const base = "charges/" + row.id + "/"
  const broughtForward = row.origin?.state === "opening" || row.origin?.state === "returned"
  const lead = leads.includes(role),
    canPay = finance.includes(role)
  const ar = row.direction === "AR",
    pay = ar ? t("登记收款", "Record receipt") : t("登记付款", "Record payment")
  const format = (n: string) => row.currency + " " + money(n, row.currency)
  const due = row.state === "invoiced" && row.due_on && row.due_on < day()
  const summary = (
    <DetailList
      items={[
        [t("往来单位", "Counterparty"), row.party],
        [t("金额", "Amount"), format(row.amount)],
      ]}
    />
  )
  return (
    <>
      <div className="noprint">
        <Heading
          title={
            <>
              {row.number}
              <Status value={due ? "overdue" : row.state} />
            </>
          }
          back="/charges"
          subtitle={
            <>
              {row.shipment ? (
                <See kind="shipments" id={row.shipment} tab="charges">
                  {row.shipment_number}
                </See>
              ) : broughtForward ? (
                t("期初往来", "Opening balance")
              ) : (
                t("独立服务", "Service")
              )}{" "}
              · {ar ? t("应收", "Receivable") : t("应付", "Payable")} · {row.item} ·{" "}
              {t(...costStages[row.cost_stage || "unclassified"])}
            </>
          }
          actions={
            <>
              {canPay && row.shipment && row.state !== "void" && (
                <button
                  className="btn"
                  onClick={() =>
                    run({
                      title: t("标记费用环节", "Classify charge"),
                      path: base + "classify",
                      version: row.version,
                      body: summary,
                      inputs: [
                        {
                          key: "cost_stage",
                          initial: row.cost_stage,
                          choices: Object.entries(costStages).map(([k, v]) => [k, t(...v)]),
                        },
                        { key: "reason", type: "area" },
                      ],
                    })
                  }
                >
                  {t("标记费用环节", "Classify charge")}
                </button>
              )}
              {row.procurement && (
                <Link className="btn" to={row.procurement.link}>
                  {t("合同采购", "Contract purchase")} · {row.procurement.number} R
                  {row.procurement.revision}
                </Link>
              )}
              {row.carrier_order && (
                <Link className="btn" to={row.carrier_order.link}>
                  {t("承运委托", "Carrier order")} · {row.carrier_order.number} R
                  {row.carrier_order.revision}
                </Link>
              )}
              {row.service && (
                <Link className="btn" to={row.service.link}>
                  {t("服务工单", "Service request")} · {row.service.number} R{row.service.revision}
                </Link>
              )}
              {row.origin && !row.origin.link && (
                <span>
                  {row.origin.number && (
                    <>
                      {t("历史来源", "Prior source")} · {row.origin.number}
                    </>
                  )}
                </span>
              )}
              {row.origin?.link && (
                <Link className="btn" to={row.origin.link}>
                  {t("来源单据", "Source")} · {row.origin.number}
                  {row.origin.row ? t(" 第 " + row.origin.row + " 行", " · Row " + row.origin.row) : ""}
                </Link>
              )}
              {lead &&
                !row.origin &&
                !row.carrier_order &&
                row.state !== "void" &&
                !Number(row.paid) && (
                  <button
                    className="btn negative"
                    onClick={() =>
                      run({
                        title: t("作废费用", "Void charge"),
                        path: base + "void",
                        version: row.version,
                        body: summary,
                        inputs: [{ key: "reason", type: "area" }],
                        danger: true,
                      })
                    }
                  >
                    {t("作废", "Void")}
                  </button>
                )}
              {["invoiced", "paid"].includes(row.state) && (
                <>
                  {paper.selector}
                  <PrintButton text={t("打印对账单", "Print statement")} />
                </>
              )}
              {canPay && !row.origin && row.state === "estimated" && (
                <Link className="btn" to={"/bills/new?charge=" + row.id}>
                  {t("合并制单", "Create grouped bill")}
                </Link>
              )}
              {canPay && !row.origin && row.state === "estimated" && (
                <button
                  className="btn primary"
                  onClick={() =>
                    run({
                      title: t("登记账单", "Record invoice"),
                      path: base + "invoice",
                      version: row.version,
                      body: summary,
                      inputs: [
                        { key: "invoice" },
                        { key: "issue_on", type: "date", optional: true, max: day() },
                        { key: "due_on", type: "date" },
                      ],
                    })
                  }
                >
                  {t("登记账单", "Record invoice")}
                </button>
              )}
              {canPay && !row.origin?.held && row.state === "invoiced" && row.direction === "AP" && (
                <Link className="btn" to={"/funds?view=fees&charge=" + row.id}>
                  {t("申请付款", "Request payment")}
                </Link>
              )}
              {canPay &&
                !(payment_review && row.direction === "AP") &&
                !row.origin?.held &&
                row.state === "invoiced" && (
                  <>
                    <CrossPay
                      group={row}
                      lines={[
                        {
                          charge: row.id,
                          number: row.number,
                          version: row.version,
                          amount: row.outstanding,
                          invoice: row.invoice,
                          item: row.item,
                        },
                      ]}
                    />
                    <button
                      className="btn primary"
                      onClick={() =>
                        run({
                          title: pay,
                          path: base + "pay",
                          version: row.version,
                          body: (
                            <Flag>
                              {t(
                                "仅登记已发生的收付款，可部分核销。",
                                "Record a completed transaction, including a partial payment.",
                              )}
                            </Flag>
                          ),
                          inputs: [
                            {
                              key: "amount",
                              type: "number",
                              label: t("本次金额", "Amount") + " · " + row.currency,
                              min: 0.001,
                              max: row.outstanding,
                              initial: row.outstanding,
                            },
                            { key: "reference", label: t("流水参考号", "Transaction reference") },
                            { key: "paid_on", type: "date", initial: day(), max: day() },
                          ],
                        })
                      }
                    >
                      {pay}
                    </button>
                  </>
                )}
            </>
          }
        />
        <div className="stack">
          <Sources data={row.directory} />
          <Card title={row.party}>
            <div className="stack">
              <div className="figures">
                <div>
                  <small>
                    {broughtForward ? t("转入余额", "Brought forward") : t("原始金额", "Original")}
                  </small>
                  <strong>{format(row.amount)}</strong>
                </div>
                <div>
                  <small>{t("已核销", "Settled")}</small>
                  <strong>{format(row.paid)}</strong>
                </div>
                <div>
                  <small>{t("待核销余额", "Outstanding")}</small>
                  <strong className={due ? "negative" : "accent"}>
                    {row.state === "estimated" ? "—" : format(row.outstanding)}
                  </strong>
                </div>
              </div>
              <ObjectDetails data={row} keys={["invoice", "due_on"]} />
              {broughtForward && row.origin?.cutoff && (
                <DetailList
                  items={[
                    [t("原开立日", "Original issue"), row.origin.issued_on || "—"],
                    [t("交接日", "Cutover"), row.origin.cutoff],
                    [
                      t("原业务号", "Prior job"),
                      row.origin.prior_job ? <JobReference match={row.origin.prior_job} /> : "—",
                    ],
                  ]}
                />
              )}
              {row.origin?.held && (
                <Flag danger>
                  {broughtForward
                    ? t("期初转回待复核，暂停核销。", "Settlement is on hold pending return review.")
                    : t("账单异议处理中，暂停核销。", "Payment on hold during dispute review.")}
                </Flag>
              )}
              {row.void_reason && <Flag danger>{row.void_reason}</Flag>}
            </div>
          </Card>
          <Card title={t("核销流水", "Settlements")} flush>
            {row.payments.length ? (
              <div className="table-wrap">
                <table className="records">
                  <thead>
                    <tr>
                      {[
                        t("日期", "Date"),
                        t("流水参考号", "Reference"),
                        t("金额", "Amount"),
                        t("登记人", "User"),
                        t("冲销原因", "Reversal reason"),
                        "",
                      ].map((s) => (
                        <th key={s}>{s}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {row.payments.map((p) => (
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
                        <td>
                          {p.reversed_reason ? <s>{format(p.amount)}</s> : format(p.amount)}
                          {p.bank_share && (
                            <small>
                              {t("银行分摊", "Bank share")} · {p.bank_share.currency}{" "}
                              {money(p.bank_share.amount, p.bank_share.currency)}
                            </small>
                          )}
                        </td>
                        <td>{p.actor_name}</td>
                        <td title={p.reversed_reason}>{p.reversed_reason || "—"}</td>
                        <td>
                          {lead && !p.reversed_reason && p.bank_share && (
                            <Link className="link" to={"/remittances/" + p.remittance}>
                              {t("核对整笔", "Review transfer")}
                            </Link>
                          )}
                          {lead && !p.reversed_reason && !p.bank_share && (
                            <button
                              className="btn tiny negative"
                              onClick={() =>
                                run({
                                  title: t("冲销流水", "Reverse payment"),
                                  version: row.version,
                                  path: base + "reverse",
                                  values: { payment: p.id },
                                  danger: true,
                                  inputs: [{ key: "reason", type: "area" }],
                                  body: (
                                    <Flag danger>
                                      {p.reference} · {format(p.amount)}
                                    </Flag>
                                  ),
                                })
                              }
                            >
                              {t("冲销", "Reverse")}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty>{t("还没有核销记录", "No payments yet")}</Empty>
            )}
          </Card>
        </div>
      </div>
      {["invoiced", "paid"].includes(row.state) && (
        <PaperLocale language={paper.language}>
          <Sheet title={paper.text("费用对账单", "Statement")} row={row}>
            <DetailList
              items={[
                [
                  paper.text("业务", "Source"),
                  row.shipment_number || row.origin?.number || paper.text("独立服务", "Service"),
                ],
                [
                  paper.text("方向", "Side"),
                  ar ? paper.text("应收", "Receivable") : paper.text("应付", "Payable"),
                ],
              ]}
            />
            <ObjectDetails data={row} keys={["invoice", "party", "item", "due_on"]} />
            <div className="sheet-amount">
              <span>
                {paper.text("原始金额", "Original")}　{format(row.amount)}
              </span>
              <b>
                {paper.text("待核销", "Outstanding")}　{format(row.outstanding)}
              </b>
            </div>
            {row.payments
              .filter((p) => !p.reversed_reason)
              .map((p) => (
                <p key={p.id}>
                  {p.paid_on}　{p.reference}　{format(p.amount)}
                </p>
              ))}
          </Sheet>
        </PaperLocale>
      )}
    </>
  )
}
