// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useParams } from "react-router-dom"
import { ChevronRight, Layers, Printer } from "lucide-react"
import { useLang } from "../api"
import { amount } from "../billing/data"
import { timestamp } from "../labels"
import { type Vocabulary, nameOf } from "../movement"
import { useClientData } from "./runtime"
import { PageTitle, Pages, Reset, SearchField, Views, type Listing, useFilters } from "./listing"
import { CurrencyField } from "./invoices"
import { ClientFile, Action } from "./actions"
import { Load, Empty, Flag } from "../ui"
import { StatementPaper, Exchange, status, type Message, type StatementCopy } from "./statementcopy"

type Statement = {
  id: number
  version: number
  number: string
  at: string
  from_on: string
  as_of: string
  status: string
  received: string | null
  currency: string
  closing: string
  available: string
  overdue: string
  count: number
  replaced: boolean
  digest: string
}
type Full = Statement & { report: StatementCopy; links: Record<string, number>; messages: Message[] }
const views: Vocabulary = {
  all: ["全部", "All"],
  pending: ["待我核对", "To review"],
  issue: ["待财务回复", "In review"],
  agreed: ["核对一致", "Agreed"],
  old: ["历史版本", "Superseded"],
}

export function ClientStatements() {
  const { t } = useLang(),
    { params, select, query } = useFilters()
  const { data, error, retry } = useClientData<Listing<Statement>>("statements" + query)
  return (
    <section className="portal-page">
      <PageTitle title={t("期间对账", "Statements")} />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField label={t("查找对账单号", "Find a statement")} />
          <label>
            {t("期间含此日", "Period includes")}
            <input
              type="date"
              value={params.get("date") || ""}
              onChange={(e) => select("date", e.target.value)}
            />
          </label>
          <CurrencyField />
        </div>
        <Views views={views} counts={data?.counts} />
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {!data.count && (
              <Empty action={<Reset />}>{t("暂无匹配的对账单", "No matching statements")}</Empty>
            )}
            {data.results.map((s) => (
              <Link key={s.id} className="if-row" to={"/client/statements/" + s.id + query}>
                <Layers size={19} />
                <div>
                  <b>{s.number}</b>
                  <small>
                    {s.from_on} → {s.as_of}
                  </small>
                </div>
                <div>
                  <span className="if-status" data-warning={s.status === "issue"}>
                    {s.replaced ? t("历史版本", "Superseded") : nameOf(t, status, s.status)}
                  </span>
                  <small>{timestamp(s.at)}</small>
                </div>
                <div>
                  <small>
                    {t("期末未结", "Amount due at close")} · {s.count} {t("项", "items")}
                  </small>
                  <strong>{amount(s.closing, s.currency)}</strong>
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

export function ClientStatement() {
  const { t, lang } = useLang(),
    { id } = useParams(),
    path = "statements/" + id
  const { data: s, error, retry } = useClientData<Full>(path)
  if (!s) return <Load error={error} retry={retry} />
  const ready = !s.replaced && ["pending", "answered"].includes(s.status)
  return (
    <section className="portal-page if-document">
      <PageTitle
        title={s.number}
        back={["/client/statements", t("期间对账", "Statements")]}
        actions={
          <>
            <ClientFile
              path={path + "/sheet?lang=" + lang}
              title={t("导出工作簿", "Export workbook")}
              name={s.number + "-" + s.currency + ".xlsx"}
            />
            <button className="btn" onClick={() => window.print()}>
              <Printer size={15} />
              {t("打印", "Print")}
            </button>
            {ready && (
              <>
                <Action
                  title={t("反馈差异", "Report discrepancy")}
                  path={path}
                  values={{ action: "issue", digest: s.digest }}
                  version={s.version}
                  max={600}
                  label={t("账单号、金额与差异", "Bill references, amounts and differences")}
                  help={t(
                    "对账差异交给财务核查。需要暂停某笔账单核销时，请在对应运费账单提出异议。",
                    "Finance will review your message. To suspend settlement of a particular bill, dispute it on the bill itself.",
                  )}
                />
                <Action
                  title={t("确认一致", "Agree statement")}
                  path={path}
                  style="btn primary"
                  values={{ action: "agreed", digest: s.digest }}
                  version={s.version}
                  max={600}
                  label={t("核对备注", "Comments")}
                  optional
                  help={
                    <>
                      {s.as_of} · {t("期末未结", "Due")} {amount(s.closing, s.currency)} ·{" "}
                      {t("预款", "Advances")} {amount(s.available, s.currency)}
                      <p>
                        {t(
                          "确认仅针对本版对账结果，不登记收付。",
                          "This confirms only this edition. No payment is recorded.",
                        )}
                      </p>
                    </>
                  }
                />
              </>
            )}
          </>
        }
      />
      {s.replaced && (
        <Flag>
          {t("此期间已有更新版，请核对最新交付。", "A newer edition exists. Check the latest release.")}
        </Flag>
      )}
      <div className="if-ends">
        <span className="if-status" data-warning={s.status === "issue"}>
          {nameOf(t, status, s.status)}
        </span>
        <small>
          {t("发布", "Published")} {timestamp(s.at)}
        </small>
      </div>
      {!!s.messages.length && (
        <section className="if-paper">
          <h2>{t("核对记录", "Reconciliation")}</h2>
          <Exchange list={s.messages} />
        </section>
      )}
      <StatementPaper doc={s.report} links={s.links} />
      <small>SHA-256 · {s.digest}</small>
    </section>
  )
}
