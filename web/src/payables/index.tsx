// SPDX-FileCopyrightText: 2026 yangbobo2021
import { providerTitle } from "../companion/model"
import { useState, useRef, useEffect } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"
import { FileUp, Search, Sparkles, FileText, ArrowRight } from "lucide-react"
import { queryString, useApp, useDebounced, useLang, useQuery } from "../api"
import { finance, money, timestamp } from "../labels"
import type { Page } from "../types"
import { DownloadButton, Empty, Flag, FormFooter, Heading, Load, Modal, Pager, useSubmit } from "../ui"
import { LedgerNav } from "../ledgerNav"
import { states } from "../billing/data"
import { Lines, Overview as ScanOverview } from "../scan"
import { mode, names, warnings, type FileInfo, type Source } from "./data"
import { Reconcile } from "./reconcile"
import { SharedRow } from "./sharereview"
import { NoteHistory } from "./credits"
import "./ap.css"

function Import({ close }: { close: () => void }) {
  const { t } = useLang(),
    { api, refresh } = useApp(),
    go = useNavigate()
  const [file, select] = useState(true)
  const save = useSubmit(async (d, key) => {
    const p = await api<Source>("payables", { key, data: d })
    refresh()
    close()
    go("/payables/" + p.id)
  })
  return (
    <Modal title={t("收录供应商账单", "Add supplier document")} close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <label>
            {t("凭据类型", "Document type")}
            <select name="kind">
              <option value="invoice">
                {t("应付账单或按原文识别", "Invoice or detect from source")}
              </option>
              <option value="credit">
                {t("贷项通知 · 冲减原应付", "Credit note · reduce billed AP")}
              </option>
            </select>
          </label>
          <div className="switcher">
            <button type="button" className={file ? "chosen" : ""} onClick={() => select(true)}>
              {t("上传原件", "Upload")}
            </button>
            <button type="button" className={file ? "" : "chosen"} onClick={() => select(false)}>
              {t("粘贴文字", "Paste text")}
            </button>
          </div>
          {file ? (
            <label>
              {t("账单文件 · 最大 8 MB", "File · 8 MB max")}
              <input type="file" required name="file" accept=".xlsx,.csv,.pdf,.txt,.jpg,.jpeg,.png" />
            </label>
          ) : (
            <label>
              {t("账单原文", "Original text")}
              <textarea
                name="text"
                rows={10}
                required
                maxLength={60000}
                placeholder={t(
                  "供应商、账单号、日期、币种和费用明细",
                  "Supplier, reference, dates, currency and lines",
                )}
              />
            </label>
          )}
          <p className="hint">
            {t(
              "可读 PDF、表格和文字会先在本地解析。扫描件可使用已配置的图像识别或人工核对。",
              "PDF text, sheets and plain text are parsed locally. Review scans by hand or use configured OCR.",
            )}
          </p>
          <details>
            <summary>{t("支持的表格与文本格式", "Sheet & text format")}</summary>
            <p>
              {t(
                "单张表格可用供应商、账单号、开票日期、到期日、币种、总计、单票号、项目、金额、税额作为表头。文字示例见下方。",
                "Sheet columns can include Vendor, Invoice No, Date, Due, Currency, Total, Job, Item, Amount and Tax. Example text below.",
              )}
            </p>
            <pre className="ap-example">
              {
                "Supplier: Acme Freight\nInvoice No: INV-208\nDate: 2026-09-12\nDue: 2026-10-12\nCurrency: USD\nS2600144 | Delivery | 150.00 | 0.00\nGrand total: USD 150.00"
              }
            </pre>
          </details>
        </div>
        <FormFooter
          busy={save.busy}
          error={save.error}
          close={close}
          submit={t("收录并读取", "Add & read")}
        />
      </form>
    </Modal>
  )
}

function List() {
  const { workspace } = useApp(),
    { t } = useLang()
  const [open, show] = useState(false)
  const [p, update] = useSearchParams()
  const q = p.get("q") || "",
    state = p.get("state") || "",
    page = Number(p.get("page")) || 1
  const data = useQuery<Page<FileInfo>>("payables?" + queryString({ q: useDebounced(q), state, page }))
  const can = finance.includes(workspace.role)
  function filter(k: string, v: string) {
    const out = new URLSearchParams(p)
    if (v) out.set(k, v)
    else out.delete(k)
    if (k !== "page") out.delete("page")
    update(out, { replace: true })
  }
  return (
    <>
      <Heading
        title={t("供应商对账", "Supplier matching")}
        subtitle={t(
          "从供应商原件找出应付预估，核对每笔实际成本。",
          "Reconcile incoming bills to expected costs before posting.",
        )}
        actions={
          can && (
            <button className="btn primary" onClick={() => show(true)}>
              <FileUp size={16} />
              {t("收录账单", "Add document")}
            </button>
          )
        }
      />
      <LedgerNav />
      <section className="card ap-index">
        <div className="card-header">
          <div className="switcher">
            {[
              ["", t("全部", "All")],
              ["pending", t("待核对", "To match")],
              ...(can ? [["review", t("贷项待审", "Credit review")]] : []),
              ["linked", t("已关联", "Linked")],
              ["archived", t("已归档", "Archived")],
            ].map(([k, v]) => (
              <button key={k} className={state === k ? "chosen" : ""} onClick={() => filter("state", k)}>
                {v}
              </button>
            ))}
          </div>
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              value={q}
              aria-label={t("查找供应商原件", "Find source")}
              placeholder={t("供应商、凭据编号或文件名", "Supplier, reference or filename")}
              onChange={(e) => filter("q", e.target.value)}
            />
          </label>
        </div>
        {data.error || !data.data ? (
          <Load {...data} />
        ) : (
          <>
            {data.data.results.map((x) => (
              <Link className="ap-file" to={"/payables/" + x.id} key={x.id}>
                <FileText size={20} />
                <div>
                  <b>
                    {x.kind === "credit" && t("贷项 · ", "Credit · ")}
                    {x.vendor || x.filename}
                  </b>
                  <small>
                    {x.number} · {x.reference || x.filename}
                  </small>
                </div>
                <div>
                  {x.archived_reason
                    ? t("已归档", "Archived")
                    : x.linked
                      ? t("已关联", "Linked")
                      : x.warnings.length
                        ? t("待补全", "Check fields")
                        : t("待核对", "To match")}
                  <small>
                    {mode(t, x.method)} · {x.count} {t("行", "lines")}
                  </small>
                </div>
                <div>
                  {timestamp(x.created_at)}
                  <small>{x.actor}</small>
                </div>
                <b className="numeric">
                  {x.kind === "credit" ? "−" : ""}
                  {x.currency}{" "}
                  {x.total && /^\d+(\.\d+)?$/.test(x.total)
                    ? money(x.total, x.currency || undefined)
                    : "—"}
                </b>
                <ArrowRight size={16} />
              </Link>
            ))}
            {!data.data.count && (
              <Empty
                action={
                  can && !state && !q ? (
                    <button className="link" onClick={() => show(true)}>
                      {t("上传 PDF、表格、图片或粘贴账单", "Upload a PDF, sheet or scan, or paste text")}
                    </button>
                  ) : null
                }
              >
                {t("没有符合条件的供应商原件", "No matching supplier documents")}
              </Empty>
            )}
            <Pager page={page} total={data.data.count} onPage={(n) => filter("page", String(n))} />
          </>
        )}
      </section>
      {open && <Import close={() => show(false)} />}
    </>
  )
}

type Command = "local" | "model" | "vision" | "archive" | "classify"
function Process({ x, code, close }: { x: Source; code: Command; close: () => void }) {
  const { api, workspace, refresh } = useApp(),
    { t } = useLang()
  const sharing = code === "model",
    classify = code === "classify",
    archive = code === "archive"
  const submit = useSubmit(async (d, key) => {
    const data = archive || classify ? { reason: d.get("reason") } : { method: code, share: sharing }
    await api("payables/" + x.id + (classify ? "/classify" : archive ? "/archive" : "/read"), {
      version: x.version,
      key,
      data,
    })
    refresh()
    close()
  })
  return (
    <Modal
      title={
        classify
          ? t("重新分类原件", "Reclassify source")
          : archive
            ? t("归档管理", "Archive")
            : t("重新读取原件", "Read original again")
      }
      close={close}
      locked={submit.busy}
    >
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <b>{x.filename}</b>
          {classify && (
            <p>
              {x.kind === "credit"
                ? t("将按应付账单重新解析原始资料。", "Reread as an AP bill.")
                : t("将按冲减原应付的贷项通知重新解析。", "Reread as a credit against billed AP.")}{" "}
              {t(
                "未保存的修订将清空，原件仍保留。",
                "Unsaved changes will be cleared. The original is retained.",
              )}
            </p>
          )}
          {archive || classify ? (
            <label>
              {t("操作依据", "Reason")}
              <textarea required maxLength={300} name="reason" />
            </label>
          ) : (
            <>
              {sharing && (
                <Flag>
                  {t(
                    "本次将把这份原件的文本或图片发送给 " +
                      providerTitle(workspace.ai_provider, t) +
                      "。请先确认资料可对外提供。",
                    "This sends this document’s text or image to " +
                      providerTitle(workspace.ai_provider, t) +
                      ". Check that you may share it.",
                  )}{" "}
                  · {workspace.model}
                </Flag>
              )}
              <p>
                {t(
                  "读取完成后会重置当前页面未提交的修改，仍需人工核对金额与凭据。",
                  "This will reset unsaved edits. Check the result against the original.",
                )}
              </p>
            </>
          )}
        </div>
        <FormFooter
          busy={submit.busy}
          close={close}
          error={submit.error}
          submit={sharing ? t("同意本次识别", "Share & read once") : t("确认", "Confirm")}
        />
      </form>
    </Modal>
  )
}

function Receipts({ x }: { x: Source }) {
  const { t } = useLang()
  return (
    <>
      {x.inspections.map((r) => (
        <section className="card" key={"port-" + r.id + "-" + r.revision + "-" + r.edition}>
          <div className="card-header">
            <h2>
              <Link className="link" to={"/work/container-fees/" + r.id}>
                {t("用箱核对", "Container fees")} · {r.number} →
              </Link>
            </h2>
            <small>
              {t("核算", "Calculation")} v{r.revision} · {t("原票", "Invoice")} v{r.edition}
            </small>
          </div>
          <div className="card-body">
            {r.state === "void"
              ? t("核对单已撤销", "Assessment voided")
              : !r.current
                ? t("历史记录", "Previous check")
                : r.held
                  ? t(
                      "有待核差异，请回用箱核对单处理。",
                      "Discrepancies recorded. Check the container fees.",
                    )
                  : t(
                      "本版原票逐项核对相符，请到核对单查看实际入账状态。",
                      "Fields matched on this edition. Check posting status on the assessment.",
                    )}
          </div>
        </section>
      ))}
      {x.results.map((r) => (
        <section className="card" key={r.bill}>
          <div className="card-header">
            <h2>
              <Link to={"/bills/" + r.bill} className="link">
                {r.number} →
              </Link>
              {states(t)[r.state]}
            </h2>
            <small>
              {r.actor} · {timestamp(r.created_at)}
            </small>
          </div>
          <p className="ap-explain">
            {r.checked.vendor} · {r.checked.reference} · {r.checked.currency} {r.checked.total} ·{" "}
            {r.checked.issue_on} → {r.checked.due_on}
          </p>
          <p className="ap-explain">
            {t("核对依据", "Evidence")} · {r.evidence}
          </p>
          <p className="ap-explain">
            {t("建议采纳", "Accepted")} {r.accepted}/{r.items.length}{" "}
            {r.amended.length
              ? " · " + t("更正了", "Edited") + " " + r.amended.map((k) => names(t)[k]).join(" / ")
              : ""}
          </p>
          {r.items.map((a, i) =>
            "allocation" in a ? (
              <SharedRow
                key={i}
                result={a.allocation}
                reason={a.reason}
                other={r.items.flatMap((v, n) =>
                  n === i
                    ? []
                    : "allocation" in v
                      ? v.allocation.parts.map((p) => p.charge)
                      : [v.charge],
                )}
              />
            ) : (
              <div className="ap-review" key={i}>
                <div>
                  <b>
                    {r.checked.lines[i].item} · {money(r.checked.lines[i].amount, r.checked.currency)}
                  </b>
                  <small>{r.checked.lines[i].ref}</small>
                </div>
                <div>
                  <Link className="link" to={"/charges/" + a.charge}>
                    {a.number} · {a.item}
                  </Link>
                  <small>
                    {a.accepted ? t("采纳", "Accepted") : t("人工选择", "Manual")} ·{" "}
                    {t("预估", "Accrued")} {money(a.estimate, r.checked.currency)}
                  </small>
                </div>
                {a.reason && <p>{a.reason}</p>}
              </div>
            ),
          )}
        </section>
      ))}
    </>
  )
}

function Inspect({ x }: { x: Source }) {
  const { t } = useLang(),
    { workspace } = useApp()
  const [command, run] = useState<Command>()
  const [focus, line] = useState<number | null>()
  const panel = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const box = panel.current,
      active = box?.querySelector<HTMLElement>(".marked")
    if (!box || !active) return
    const rect = box.getBoundingClientRect(),
      mark = active.getBoundingClientRect()
    if (mark.top < rect.top || mark.bottom > rect.bottom)
      box.scrollTop += mark.top - rect.top - rect.height / 3
  }, [focus])
  const can = finance.includes(workspace.role),
    available = can && !x.linked && !x.archived_reason
  const image = x.mime.startsWith("image/"),
    pdf = x.mime === "application/pdf"
  return (
    <>
      <Heading
        back="/payables"
        title={(x.kind === "credit" ? t("供应商贷项 · ", "Supplier credit · ") : "") + x.number}
        subtitle={x.filename + " · " + mode(t, x.method)}
        actions={
          <>
            <DownloadButton path={"payables/" + x.id + "/original"} name={x.filename} />
            {x.message && (
              <DownloadButton
                path={"payables/" + x.id + "/message"}
                name={x.message.filename}
                label={t("下载原邮件", "Download email")}
              />
            )}

            {can && !x.linked && (
              <button className="btn" onClick={() => run("archive")}>
                {x.archived_reason ? t("恢复", "Restore") : t("归档", "Archive")}
              </button>
            )}
          </>
        }
      />
      {x.message && (
        <div className="ap-envelope">
          <FileText size={16} />
          <span>{x.message.filename}</span>
          <b>
            {x.message.part ? t("附件 ", "Attachment ") + x.message.part : t("邮件正文", "Message body")}
          </b>
          <details>
            <summary>{t("原邮件校验值", "Email checksum")}</summary>
            <code>SHA-256 · {x.message.checksum}</code>
          </details>
        </div>
      )}
      <div className="ap-grid">
        <aside className="card ap-source">
          <div className="card-header">
            <h2>{t("原件内容", "Source text")}</h2>
            <small>
              {x.actor} · {timestamp(x.created_at)}
            </small>
          </div>
          {x.extracted.scan && <ScanOverview data={x.extracted.scan} />}
          {x.text ? (
            <Lines
              text={x.text}
              data={x.extracted.scan}
              marked={focus}
              panel={panel}
              className="ap-text"
            />
          ) : (
            <Empty>
              {t("尚未读取到文字，可下载原件对照。", "Download the original to check it manually.")}
            </Empty>
          )}
          <div className="ap-commands">
            <small title={x.checksum}>SHA-256 · {x.checksum.slice(0, 16)}…</small>
            {available && (
              <div className="actions">
                {!x.results.length && !x.corrections.length && (
                  <button className="btn tiny" onClick={() => run("classify")}>
                    {x.kind === "invoice"
                      ? t("改按贷项核对", "Treat as credit")
                      : t("改按账单核对", "Treat as invoice")}
                  </button>
                )}
                {workspace.vision && (image || pdf) && (
                  <button className="btn tiny" onClick={() => run("vision")}>
                    {t("本机识别", "Local OCR")}
                  </button>
                )}
                {workspace.ai && workspace.provider && (image || x.text) && (
                  <button className="btn tiny ai" onClick={() => run("model")}>
                    <Sparkles size={14} />
                    {t("用模型读取", "Read with model")}
                  </button>
                )}
                {x.method !== "local" && (
                  <button className="btn tiny" onClick={() => run("local")}>
                    {t("恢复本地解析", "Reset parser")}
                  </button>
                )}
              </div>
            )}
          </div>
        </aside>
        <div className="stack">
          {!!x.archived_reason && (
            <Flag>
              {t("已归档", "Archived")} · {x.archived_reason}
            </Flag>
          )}
          {x.warnings.length > 0 && !x.linked && <Flag>{warnings(t, x.warnings)}</Flag>}
          {available && <Reconcile packet={x} focus={line} />}
          <Receipts x={x} />
          <NoteHistory packet={x} />
          {!can && !x.results.length && !x.corrections.length && !x.inspections.length && (
            <Flag>{t("此原件尚未核对送审", "Not submitted for approval yet.")}</Flag>
          )}
        </div>
      </div>
      {command && <Process x={x} code={command} close={() => run(undefined)} />}
    </>
  )
}
export default function Payables() {
  const { id } = useParams()
  const data = useQuery<Source>(id ? "payables/" + id : null)
  if (!id) return <List />
  if (data.error || !data.data) return <Load {...data} />
  return <Inspect x={data.data} key={id + ":" + data.data.version} />
}
