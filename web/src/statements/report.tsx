// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Threads } from "./response"
import { FinancialDelivery } from "../billing/portal"
import { StatementPaper, type StatementCopy } from "../client/statementcopy"
import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { Printer } from "lucide-react"
import { useApp, useLang, queryString } from "../api"
import { finance, money, timestamp } from "../labels"
import { DownloadButton, Heading, Flag, Empty, Modal, FormFooter, useSubmit } from "../ui"
import { amount, side } from "../billing/data"
import { buckets, eventNames, ageNames, type Report, type Edition } from "./data"

function Confirm({ data, close }: { data: Report; close: () => void }) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp()
  const navigate = useNavigate()
  const { period: p, summary: s } = data
  const save = useSubmit(async (_, key) => {
    const item = await api<Edition>("statements", { key, data: { ...p, digest: data.digest } })
    notice(t("已保存对账版本", "Statement saved"))
    close()
    refresh()
    navigate("/statements/" + item.id)
  })
  return (
    <Modal title={t("保存对账版本", "Save statement")} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <h3>{s.party}</h3>
          <p>
            {p.from_on} → {p.as_of}　{side(p.direction, t)} · {amount(s.closing, s.currency)}
          </p>
          <Flag>
            {t(
              "将保留当前余额和明细，方便日后核对补录或更正。此操作不会锁账或向对方发送文件。",
              "Preserve this version to compare future backdated entries and corrections. Periods remain open. No file is sent.",
            )}
          </Flag>
        </div>
        <FormFooter
          busy={save.busy}
          error={save.error}
          close={close}
          submit={t("保存版本", "Save version")}
        />
      </form>
    </Modal>
  )
}

export function Detail({ data, edition }: { data: Report; edition?: Edition }) {
  const { t, lang } = useLang(),
    { workspace } = useApp()
  const [saving, set] = useState(false)
  const { period: p, summary: s } = data
  const ar = p.direction === "AR"
  const c = s.currency
  const m = (v: string) => money(v, c)
  const names = eventNames(t)
  const rows = [
    [t("期初未结", "Opening balance"), s.opening],
    ...(s.transfer ? [[t("期初迁入净额", "Net carried in"), s.transfer]] : []),
    [t("本期开立", "Billed"), s.booked],
    [t("账单冲减", "Credits and voids"), s.credits],
    [ar ? t("收款核销", "Bank receipts") : t("付款核销", "Bank payments"), s.bank],
    [t("收付冲回", "Reversed"), s.reversed],
    ...(s.fx_applied ? [[t("异币抵账净额", "Net cross-currency settlement"), s.fx_applied]] : []),
    [t("预款抵扣", "Advance applied"), s.offset],
    [t("抵扣冲回", "Reinstated"), s.restored],
    [t("期末未结", "Closing balance"), s.closing],
  ]
  const pre = [
    [t("期初预款", "Opening advances"), s.advance_opening],
    [t("本期预款", "Advances"), s.advances],
    [t("本期退回", "Refunds"), s.refunds],
    [t("期末可用", "Available at close"), s.available],
  ]
  const x = edition
    ? "statements/" + edition.id + "/sheet?lang=" + lang
    : "statements/period?" + queryString({ ...p, lang, export: 1 })
  const h = ageNames(t)
  const list =
    "/statements?" +
    queryString({ from_on: p.from_on, as_of: p.as_of, direction: p.direction, currency: c })
  return (
    <>
      <div className="noprint">
        <Heading
          title={s.party}
          back={edition ? "/statements?archive=1" : list}
          subtitle={
            (edition ? edition.number + " · " : "") +
            side(p.direction, t) +
            " · " +
            c +
            " · " +
            p.from_on +
            " → " +
            p.as_of
          }
          actions={
            <>
              <DownloadButton
                path={x}
                label={t("导出工作簿", "Export workbook")}
                name={(edition?.number || "statement-" + p.as_of) + "-" + c + ".xlsx"}
              />
              <button className="btn" onClick={() => window.print()}>
                <Printer size={16} />
                {t("打印对账单", "Print statement")}
              </button>
              {edition && ar && finance.includes(workspace.role) && (
                <FinancialDelivery<StatementCopy>
                  path={"statements/" + edition.id + "/portal"}
                  title={t("门户交付", "Customer portal")}
                  published={t("已发布对账单", "Statement released")}
                  paper={(body) => <StatementPaper doc={body} />}
                >
                  <small>
                    {t(
                      "客户将看到整段期间的往来和期末余额。本版会取代向同一联系人发布的相同期间和币种的旧版。",
                      "Shows the full period and closing balances. Replaces the same period and currency for this contact.",
                    )}
                  </small>
                </FinancialDelivery>
              )}
              {!edition && finance.includes(workspace.role) && (
                <button className="btn primary" onClick={() => set(true)}>
                  {t("保存对账版本", "Save statement")}
                </button>
              )}
            </>
          }
        />
        {edition && (
          <div className="period-note">
            <span>
              {t("保留版本", "Saved edition")} · {timestamp(edition.created_at)} · {edition.actor}
            </span>
            <Link className="link" to={"/statements?" + queryString({ ...p })}>
              {t("查看重算结果", "Recalculate period")} ↗
            </Link>
          </div>
        )}
      </div>
      {edition && !!edition.threads?.length && <Threads st={edition} />}
      <section className="period-paper">
        <header className="only-print">
          <h1>
            {t("往来对账单", "Statement of account")} · {c}
          </h1>
          <p>
            {data.office}　·　{edition?.number || t("当前版本", "Current version")}
          </p>
          <p>
            {s.party}　·　{side(p.direction, t)}　·　{p.from_on} → {p.as_of}
          </p>
        </header>
        <div className="stack">
          <section className="card period-book">
            <div className="card-header">
              <h2>
                {t("未结账款", "Account balance")} · {c}
              </h2>
              <span>
                {t("本期开立及冲减所含净税额", "Net tax in invoices and credits")} {m(s.tax)}
              </span>
            </div>
            <div className="period-figures">
              {rows.map(([k, v]) => (
                <div key={k}>
                  <small>{k}</small>
                  <b>{m(v)}</b>
                </div>
              ))}
            </div>
            <div className="period-figures alt">
              {pre.map(([k, v]) => (
                <div key={k}>
                  <small>{k}</small>
                  <b>{m(v)}</b>
                </div>
              ))}
            </div>
            <footer>
              {ar ? t("本期现金净流入", "Net cash received") : t("本期现金净流出", "Net cash paid")}{" "}
              <b>{amount(s.cash, c)}</b> ·{" "}
              {s.fx_cash && (
                <>
                  {t("其中异币收付净额", "Including cross-currency cash")} <b>{amount(s.fx_cash, c)}</b>{" "}
                  ·{" "}
                </>
              )}
              {t(
                "预款仅在抵扣确认后减少未结账款。",
                "Advances reduce the amount due only when applied.",
              )}
            </footer>
          </section>
          {s.inferred && (
            <Flag>
              {t(
                "部分日期根据已有凭据推定，以星号标识。请对照原件。",
                "An asterisk identifies an inferred date. Verify against original evidence.",
              )}
            </Flag>
          )}
          <section className="card period-book">
            <div className="card-header">
              <h2>{t("期末账龄", "Aging at close")}</h2>
              <b>
                {t("已逾期", "Overdue")} {amount(s.overdue, c)}
              </b>
            </div>
            <div className="period-ages">
              {buckets.map((k, i) => (
                <div key={k}>
                  <small>{h[i]}</small>
                  <b>{m(s[k])}</b>
                  <span
                    style={{
                      width: (Number(s.closing) ? (Number(s[k]) / Number(s.closing)) * 100 : 0) + "%",
                    }}
                  />
                </div>
              ))}
            </div>
          </section>
          <section className="card">
            <div className="card-header">
              <h2>
                {t("期间明细", "Activity")} · {data.history.length}
              </h2>
            </div>
            {data.history.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      {[
                        t("业务日", "Date"),
                        t("事项 / 凭据", "Event / Reference"),
                        t("单票 / 费用", "Job / Charge"),
                        t("未结变动", "Change"),
                        t("未结余额", "Due"),
                        t("预款变动", "Advance Δ"),
                        t("预款余额", "Advances"),
                        ...(s.fx_cash ? [t("异币银行变动", "Cross-currency cash")] : []),
                      ].map((v, i) => (
                        <th key={v} className={i >= 3 ? "numeric" : ""}>
                          {v}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.history.map((x, i) => (
                      <tr key={i}>
                        <td>
                          {x.day}
                          {x.inferred ? "*" : ""}
                        </td>
                        <td>
                          {names[x.event]}
                          <small>
                            {x.remittance ? (
                              <Link className="link" to={"/remittances/" + x.remittance}>
                                {x.event === "offset" || x.event === "restore"
                                  ? x.transaction
                                  : x.reference}
                              </Link>
                            ) : (
                              x.reference
                            )}
                          </small>
                        </td>
                        <td>
                          {x.charge ? (
                            <Link className="link" to={"/charges/" + x.charge}>
                              {x.invoice}
                            </Link>
                          ) : (
                            x.number
                          )}
                          <small>
                            {x.job} · {x.item || x.number}
                          </small>
                        </td>
                        {[x.delta, x.balance, x.funds, x.available].map((v, j) => (
                          <td key={j} className="numeric">
                            {m(v)}
                          </td>
                        ))}
                        {s.fx_cash && (
                          <td className="numeric">{x.cash_delta ? m(x.cash_delta) : "—"}</td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty>{t("本期没有变动", "No activity in this period")}</Empty>
            )}
          </section>
          <section className="card">
            <div className="card-header">
              <h2>
                {t("期末未结明细", "Open items at close")} · {data.open.length}
              </h2>
              <b>{amount(s.closing, c)}</b>
            </div>
            {data.open.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      {[
                        t("原账单", "Invoice"),
                        t("单票 / 费用", "Job / Service"),
                        t("到期日", "Due"),
                        t("逾期天数", "Days late"),
                        t("有效金额", "Net billed"),
                        t("已核销", "Applied"),
                        t("未结", "Balance"),
                      ].map((v, i) => (
                        <th key={v} className={i >= 3 ? "numeric" : ""}>
                          {v}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.open.map((x) => (
                      <tr key={x.charge}>
                        <td>
                          <Link to={"/charges/" + x.charge} className="link">
                            {x.invoice}
                          </Link>
                          <small>
                            {x.issued}
                            {x.inferred ? "*" : ""}
                          </small>
                        </td>
                        <td>
                          {x.shipment && (
                            <Link className="link" to={"/shipments/" + x.shipment + "?tab=charges"}>
                              {x.job}
                            </Link>
                          )}
                          <small>{x.item}</small>
                        </td>
                        <td>{x.due}</td>
                        <td className="numeric">{x.days > 0 ? x.days : "—"}</td>
                        {[x.amount, x.paid, x.balance].map((v, j) => (
                          <td key={j} className="numeric">
                            {m(v)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty>{t("期末无未结费用", "No unpaid items at close")}</Empty>
            )}
          </section>
          <div className="noprint actions">
            <Link
              className="btn"
              to={"/aging?" + queryString({ party: s.party, currency: c, direction: p.direction })}
            >
              {t("转到今日核销", "Open current settlement")}
            </Link>
            <Link
              className="link"
              to={
                "/statements?" +
                queryString({ archive: 1, party: s.party, currency: c, direction: p.direction })
              }
            >
              {t("历次对账版本", "Saved versions")} ↗
            </Link>
          </div>
        </div>
      </section>
      {saving && <Confirm data={data} close={() => set(false)} />}
    </>
  )
}
