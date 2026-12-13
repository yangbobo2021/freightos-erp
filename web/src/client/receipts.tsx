// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useParams } from "react-router-dom"
import { ChevronRight, ReceiptText } from "lucide-react"
import { useLang } from "../api"
import { timestamp } from "../labels"
import { amount } from "../billing/data"
import { type Vocabulary, nameOf } from "../movement"
import { type Detail, type Summary, statuses } from "../receipts/data"
import { useClientData } from "./runtime"
import { PageTitle, Pages, Reset, SearchField, Views, type Listing, useFilters } from "./listing"
import { NoticeButton } from "./remitform"
import { CurrencyField } from "./invoices"
import { ClientFile, Action } from "./actions"
import { Load, Empty, Flag } from "../ui"

const views: Vocabulary = {
  all: ["全部", "All"],
  pending: ["待核实", "Pending"],
  done: ["已核实流水", "Reviewed receipts"],
  closed: ["退回与撤回", "Returned or withdrawn"],
}

export function ClientReceipts() {
  const { t } = useLang(),
    { query } = useFilters()
  const { data, error, retry } = useClientData<Listing<Summary>>("receipts" + query)
  return (
    <section className="portal-page">
      <PageTitle title={t("付款通知", "Payment notices")} actions={<NoticeButton />} />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField label={t("查找付款参考或通知号", "Payer reference or notice number")} />
          <CurrencyField />
        </div>
        <Views views={views} counts={data?.counts} />
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {!data.count && (
              <Empty action={<Reset />}>{t("暂无匹配的付款通知", "No matching payment notices")}</Empty>
            )}
            {data.results.map((s) => (
              <Link key={s.id} className="if-row" to={"/client/receipts/" + s.id + query}>
                <ReceiptText size={19} />
                <div>
                  <b>{s.reference}</b>
                  <small>
                    {s.number} · {s.paid_on}
                  </small>
                </div>
                <div>
                  <span className="if-status" data-warning={s.state !== "confirmed"}>
                    {nameOf(t, statuses, s.state)}
                  </span>
                </div>
                <div>
                  <strong>{amount(s.amount, s.currency)}</strong>
                  <small>
                    {t("有效核销", "Applied")} {amount(s.effective, s.currency)}
                  </small>
                </div>
                <ChevronRight size={16} />
              </Link>
            ))}
            <Pages data={data} />
          </>
        )}
      </div>
    </section>
  )
}

export function ClientReceipt() {
  const { t } = useLang(),
    { id } = useParams(),
    path = "receipts/" + id
  const { data: d, error, retry } = useClientData<Detail>(path)
  if (!d) return <Load error={error} retry={retry} />
  const value = (x: string) => amount(x, d.currency)
  return (
    <section className="portal-page if-document">
      <PageTitle
        title={d.number}
        back={["/client/receipts", t("付款通知", "Payment notices")]}
        actions={
          <>
            {d.state === "pending" && (
              <Action
                title={t("撤回通知", "Withdraw notice")}
                danger
                path={path}
                values={{ action: "withdraw" }}
                version={d.version}
                label={t("撤回原因", "Reason")}
              />
            )}
            {["returned", "withdrawn"].includes(d.state) && <NoticeButton />}
          </>
        }
      />
      <div className="if-account">
        <header className="if-ends">
          <div>
            <small>{t("当前有效核销", "Currently applied")}</small>
            <h2>{value(d.effective)}</h2>
          </div>
          <div>
            <span className="if-status" data-warning={d.state !== "confirmed"}>
              {nameOf(t, statuses, d.state)}
            </span>
            {d.booked_on && (
              <small>
                {t("入账日", "Received on")} {d.booked_on}
              </small>
            )}
          </div>
        </header>
      </div>
      {d.state === "pending" && (
        <Flag>{t("付款信息已提交，仍需财务核实到账。", "Submitted for confirmation by finance.")}</Flag>
      )}
      {d.reply && (
        <section className="if-paper">
          <b>
            {d.state === "withdrawn" ? t("撤回原因", "Reason") : t("财务答复", "Response from finance")}{" "}
            {d.decision && timestamp(d.decision)}
          </b>
          <p>{d.reply}</p>
        </section>
      )}
      <section className="if-paper">
        <div className="if-ends">
          <div>
            <h2>{d.sender}</h2>
            <small>
              {d.reference} · {d.paid_on}
            </small>
          </div>
          <strong>{value(d.amount)}</strong>
        </div>
        <p>{d.note}</p>
        <h3>{t("付款人指定分配", "Payer instructions")}</h3>
        <div className="if-lines">
          {d.items.map((l, i) => (
            <div className="if-ends" key={i}>
              {l.delivery ? (
                <Link className="link" to={"/client/bills/" + l.delivery}>
                  {l.reference} ↗
                </Link>
              ) : (
                <span>{t("账单已停止展示", "Bill hidden")}</span>
              )}
              <b>{value(l.amount)}</b>
            </div>
          ))}
        </div>
        {d.filename && (
          <div className="if-ends">
            <span>{d.filename}</span>
            <ClientFile path={path + "/file"} name={d.filename} checksum={d.checksum} />
          </div>
        )}
        <small>
          {t("提交时间", "Submitted")} · {timestamp(d.at)}
        </small>
      </section>
    </section>
  )
}
