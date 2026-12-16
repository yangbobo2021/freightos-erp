// SPDX-FileCopyrightText: 2026 yangbobo2021
import { providerTitle } from "./companion/model"
import { RelatedPlans } from "./outcomes/related"
import { SourceLine, sourceLabel, ModelEvidence, TableNotes } from "./reading"
import { SheetPanel } from "./loadsheet/panel"
import { needsNote } from "./loadsheet/data"
import { Journey } from "./sales/journey"
import { Prepare } from "./studio"
import { commercial, terminalStage } from "./labels"
import { useState, useRef, useEffect } from "react"
import { Options as ScanOptions, Originals, Record as ScanRecord } from "./scan"
import { compare, type Scan, type Mark } from "./scan/data"
import { OriginalImage, Thread, AskClient, ReplyButton, AttachmentEvidence } from "./inbound"
import { Link, useNavigate } from "react-router-dom"
import { Archive, Check, FileText, Paperclip, Sparkles, ArrowRight, RotateCcw } from "lucide-react"
import { ApiError, useApp, useLang, useQuery } from "./api"
import { desk, documents, writers, sales, timestamp } from "./labels"
import { label, Evidence, Coverage } from "./recall/scope"
import { ReuseControl } from "./recall/controls"
import { describe, nameOf } from "./movement"
import { channels } from "./rfq/data"
import { DownloadButton, Flag, Heading, Spinner, Status, useSubmit, DetailList } from "./ui"
import { RelatedCard, Card, See, Difference, type PanelProps } from "./panels"
import { CustomerField, ReviewFields } from "./editor"
import type { Doc, Mail, Job, Recall, ProviderCheck } from "./types"

type Values = Record<string, string>
function HistoryHints({
  memory,
  values,
  apply,
  chosen,
  undo,
  scope,
}: {
  memory: Recall
  values: Values
  apply: (keys: string[]) => void
  chosen: string[]
  undo: (keys: string[]) => void
  scope?: Mail["history_scope"]
}) {
  const { t } = useLang()
  const rows = Object.entries(memory.suggestions)
  const available = rows.filter(([k]) => !values[k]?.trim()).map(([k]) => k)
  const inherited = chosen.filter((k) => values[k] === memory.suggestions[k]?.value)
  return (
    <section className="recall-panel">
      <h3>
        <Sparkles size={15} />
        {t("相似委托建议", "From similar enquiries")}
      </h3>
      <p>
        {memory.customer.name} ·{" "}
        {t(
          "本票要求请与客户核实。只填入空白字段。",
          "Verify the current instructions. Only blank fields can be filled.",
        )}
      </p>
      {scope && <Coverage scope={scope} />}
      {rows.map(([key, row]) => (
        <div className="recall-row" key={key}>
          <div>
            <small>{label(t, key, values.mode)}</small>
            <strong>{describe(t, key, row.value)}</strong>
            <Evidence row={row} />
          </div>
          {inherited.includes(key) ? (
            <button type="button" className="btn tiny" onClick={() => undo([key])}>
              {t("撤销填入", "Undo")}
            </button>
          ) : values[key]?.trim() ? (
            <small>{chosen.includes(key) ? t("已调整", "Adjusted") : t("已填写", "Entered")}</small>
          ) : (
            <button type="button" className="btn tiny" onClick={() => apply([key])}>
              {t("填入", "Apply")}
            </button>
          )}
        </div>
      ))}
      {available.length > 0 && (
        <button type="button" className="btn ai" onClick={() => apply(available)}>
          {t("关联客户并补全空白", "Link customer & fill blanks")} · {available.length}
        </button>
      )}
      {!!inherited.length && (
        <div className="recall-undo">
          <small>{t("仅草稿，手动调整会保留。", "Draft only. Manual edits are kept.")}</small>
          <button className="link" type="button" onClick={() => undo(inherited)}>
            {t("清除沿用值", "Remove inherited values")}
          </button>
        </div>
      )}
    </section>
  )
}

export function ReviewView({ row, run }: PanelProps<Mail | Doc>) {
  const { t } = useLang(),
    { api, workspace, notice, open, refresh, members } = useApp()
  const navigate = useNavigate()
  const isMail = "subject" in row
  const kind = isMail ? "inbox" : "documents"
  const path = kind + "/" + row.id
  const context = useQuery<Job>(isMail ? null : "shipments/" + row.shipment)
  const [values, set] = useState<Values>(row.fields)
  const sheets = (isMail ? row.attachments.filter((f) => !f.replaced_by) : [row]).filter(
    (f) => f.loadsheet?.digest,
  )
  const [checkedSheets, checkSheets] = useState<string[]>([])
  const needNote = sheets.some((f) => needsNote(f.loadsheet!, values))
  const [revision, revise] = useState(row.version)
  const [customer, choose] = useState<number | null>(isMail ? row.customer : null)
  const [recall, setRecall] = useState<{
    signature: string
    keys: string[]
    values: Values
    customer: number
  }>()
  const staleRecall = !!(isMail && recall && recall.signature !== row.recall?.signature)
  function applyHistory(keys: string[]) {
    if (!isMail || !row.recall || staleRecall) return
    const memory = row.recall
    const filled = keys.filter((k) => memory.suggestions[k] && !values[k]?.trim())
    if (!filled.length) return
    const additions = Object.fromEntries(filled.map((k) => [k, memory.suggestions[k].value]))
    set({ ...values, ...additions })
    choose(memory.customer.id)
    setRecall({
      signature: memory.signature,
      keys: [...new Set([...(recall?.keys || []), ...filled])],
      values: { ...recall?.values, ...additions },
      customer: memory.customer.id,
    })
  }
  function undo(keys: string[]) {
    if (!recall) return
    const next = { ...values },
      saved = { ...recall.values }
    for (const key of keys) {
      if (next[key] === saved[key]) delete next[key]
      delete saved[key]
    }
    set(next)
    const remaining = recall.keys.filter((k) => !keys.includes(k))
    setRecall(remaining.length ? { ...recall, keys: remaining, values: saved } : undefined)
  }
  const [extracting, toggle] = useState(false)
  const [checks, setChecks] = useState<Record<string, ProviderCheck>>()
  const [confirmed, confirm] = useState<Values>(isMail && row.reviewed_by ? row.fields : {})
  const [proposal, setProposal] = useState<number>()
  const [scans, read] = useState<Scan[]>([])
  const [mark, highlight] = useState<Mark>()
  const [scanChecked, checkedScan] = useState<Values>({})
  const readings = compare(scans, row, values, scanChecked)
  const target = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (scans.length && window.matchMedia("(max-width: 850px)").matches)
      target.current?.scrollIntoView({ block: "center" })
  }, [scans])
  const [failure, fail] = useState("")
  const changed = revision !== row.version
  const archived = isMail ? row.state === "archived" : !!row.archived_reason
  const active =
    !archived && (isMail ? row.state !== "won" : !!context.data && !terminalStage(context.data.stage))
  const edit = active && writers[kind].includes(workspace.role)
  const allowModel = edit && workspace.ai && workspace.provider
  const status = isMail ? row.state : archived ? "archived" : row.reviewed_by ? "verified" : "pending"
  const pickScan = (key: string, value: string) => {
    set({ ...values, [key]: value })
    if (isMail && row.conflicts.includes(key)) confirm({ ...confirmed, [key]: value })
    checkedScan({ ...scanChecked, [key]: value })
  }
  async function extract(mode: "vision" | "external", attachment?: number) {
    if (extracting || changed) return
    if (mode === "vision" && scans.length >= 20 && !scans.some((s) => s.attachment === attachment)) {
      fail(
        t(
          "本轮最多核对 20 份扫描件，请先完成现有复核。",
          "Review up to 20 scans together. Finish this batch first.",
        ),
      )
      return
    }
    toggle(true)
    fail("")
    try {
      const data = await api<
        | (Scan & { mode: "vision" })
        | { mode: "openai" | "bigmodel"; checks: Record<string, ProviderCheck>; proposal: number }
      >("assist", {
        data: {
          id: row.id,
          purpose: isMail ? "inbox" : "document",
          mode: mode === "vision" ? mode : workspace.ai_provider,
          attachment,
        },
      })
      if (data.mode === "vision") {
        const name = isMail
          ? row.attachments.find((r) => r.id === attachment)?.filename || row.number
          : row.filename
        read((old) => [...old.filter((v) => v.attachment !== attachment), { ...data, attachment, name }])
        highlight({ proposal: data.proposal, line: 0 })
        checkedScan({})
      } else {
        setChecks(data.checks)
        setProposal(data.proposal)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      toggle(false)
    }
  }
  const reset = (next: Mail | Doc = row) => {
    revise(next.version)
    checkSheets([])
    setProposal(undefined)
    setChecks(undefined)
    setRecall(undefined)
    set(next.fields)
    choose("subject" in next ? next.customer : null)
    confirm("subject" in next && next.reviewed_by ? next.fields : {})
    read([])
    checkedScan({})
    highlight(undefined)
    fail("")
  }
  const submit = useSubmit(async (form, key) => {
    if (recall && (staleRecall || recall.customer !== customer))
      throw Error(t("请先清除失效的沿用值。", "Remove outdated suggestions first."))
    if (readings.pending.size)
      throw Error(
        t(
          "请逐项确认扫描差异，修改后需重新核对最终采用值。",
          "Check each conflicting reading and confirm the final value after any edits.",
        ),
      )
    const checked = isMail ? row.conflicts.filter((k) => confirmed[k] && confirmed[k] === values[k]) : []
    if (isMail && checked.length !== row.conflicts.length)
      throw Error(t("请逐项核实不同来源的差异值。", "Resolve each source mismatch first."))
    if (sheets.some((f) => !checkedSheets.includes(f.loadsheet!.digest)))
      throw Error(t("请先勾选每份装箱表的核对确认。", "Check each packing sheet above first."))
    const payload = isMail
      ? {
          fields: values,
          customer,
          confirmed: checked,
          recall: recall ? { keys: recall.keys, signature: recall.signature } : undefined,
        }
      : { fields: values, note: form.get("note") }
    const result = await api<Mail | Doc>(path + "/review", {
      version: revision,
      key,
      data: {
        ...payload,
        proposal,
        scans: scans.map((s) => s.proposal),
        scan_confirmed: scanChecked,
        checked_sheets: checkedSheets,
        sheet_note: form.get("note") || "",
      },
    }).catch((error) => {
      if (recall && error instanceof ApiError && error.status === 409) refresh()
      throw error
    })
    revise(result.version)
    checkSheets([])
    setProposal(undefined)
    setChecks(undefined)
    setRecall(undefined)
    set(result.fields)
    confirm(result.fields)
    read([])
    checkedScan({})
    highlight(undefined)
    fail("")
    notice(t("已保存复核结果", "Review saved"))
    refresh()
    if (!isMail) {
      if (!sheets.length)
        navigate(
          row.handoff?.case?.resume
            ? row.handoff.case.to
            : "/shipments/" + row.shipment + "?tab=documents",
        )
      else document.querySelector(".ls-sheet")?.scrollIntoView({ block: "start" })
    }
  })
  const dirty =
    Object.keys({ ...values, ...row.fields }).some(
      (key) => (values[key] || "") !== (row.fields[key] || ""),
    ) ||
    (isMail && customer !== row.customer)
  const quote = () => {
    if (isMail)
      open({
        kind: "quotes",
        initial: {
          quantity: "",
          equipment: "",
          ...row.fields,
          opportunity: row.opportunity?.id,
          opportunity_version: row.opportunity?.version,
          enquiry: row.id,
          enquiry_version: row.version,
          customer: row.customer,
        },
      })
  }
  const canConvert =
    isMail && active && row.opportunity?.phase !== "lost" && sales.includes(workspace.role)
  const image = !isMail && ["image/jpeg", "image/png"].includes(row.mime)
  const text = isMail ? row.body : row.text
  return (
    <>
      <Heading
        back={"/" + kind}
        title={
          <>
            <span className="break-title">{isMail ? row.subject : row.filename}</span>
            <Status value={status} />
          </>
        }
        subtitle={
          <>
            {row.number} ·{" "}
            {isMail ? (
              [nameOf(t, channels, row.channel), row.client?.contact || row.sender]
                .filter(Boolean)
                .join(" · ")
            ) : (
              <>
                <See kind="shipments" id={row.shipment} tab="documents">
                  {row.shipment_number}
                </See>{" "}
                · {t(...documents[row.kind])}
              </>
            )}{" "}
            · {timestamp(row.created_at)}
          </>
        }
        actions={
          <>
            {edit && (
              <button
                className="btn"
                onClick={() =>
                  run({
                    title: t("归档", "Archive"),
                    path: path + "/archive",
                    version: row.version,
                    inputs: [{ key: "reason", type: "area" }],
                    danger: true,
                    body: (
                      <Flag>
                        {isMail
                          ? t(
                              "保留原始内容，停止处理该委托。",
                              "Keep the original and stop work on this enquiry.",
                            )
                          : t(
                              "保留原件并从当前单证差异比对中排除。",
                              "Retain the original and exclude this document from active checks.",
                            )}
                      </Flag>
                    ),
                  })
                }
              >
                <Archive size={16} />
                {t("归档", "Archive")}
              </button>
            )}
            {isMail && desk.includes(workspace.role) && (
              <Link to={"/rfqs/" + row.id} className="btn">
                {t("询价进度", "Enquiry progress")}
              </Link>
            )}
            {isMail && edit && row.client && (
              <AskClient
                row={row}
                update={reset}
                disabled={dirty || changed || extracting || submit.busy}
              />
            )}
            {isMail && edit && (
              <ReplyButton
                row={row}
                update={reset}
                disabled={dirty || changed || extracting || submit.busy}
              />
            )}
            {isMail && active && row.opportunity?.phase !== "lost" && (
              <Prepare input={{ source: row.id }} />
            )}
            {isMail && row.source_name && (
              <DownloadButton name={row.source_name} path={path + "/original"} />
            )}
            {!isMail && <DownloadButton name={row.filename} path={path + "/original"} />}
            {isMail && row.opportunity ? (
              <Link className="btn" to={"/pipeline/" + row.opportunity.id}>
                {t("销售机会", "Opportunity")} · {row.opportunity.number}
              </Link>
            ) : (
              isMail &&
              canConvert &&
              row.customer &&
              row.reviewed_at &&
              !dirty &&
              !changed && (
                <Link className="btn" to={"/pipeline?new=1&enquiry=" + row.id}>
                  {t("新建销售机会", "New opportunity")}
                </Link>
              )
            )}
            {canConvert && (
              <button
                className="btn primary"
                disabled={dirty || changed || submit.busy || row.state === "new"}
                onClick={quote}
              >
                {t("创建报价", "Create quote")}
                <ArrowRight size={15} />
              </button>
            )}
          </>
        }
      />
      <div className="stack">
        {isMail && <RelatedPlans kind="inbox" row={row} />}
        {isMail && row.outdated?.length > 0 && (
          <Flag danger>
            {t(
              "旧报价已暂停使用。请核对补件并联系销售处理。",
              "Earlier quotes are on hold. Verify the reply and contact sales.",
            )}
            {row.outdated.map((q) => (
              <Link key={q.id} to={"/quotes/" + q.id} className="link">
                {" "}
                · {q.number} ↗
              </Link>
            ))}
          </Flag>
        )}
        {isMail && !!row.edition && row.state === "new" && (
          <Flag>
            {t(
              "新值仅填入空白字段。请核实此前的取值和客户的最新要求。",
              "New values fill blanks only. Verify earlier values against the latest instructions.",
            )}
          </Flag>
        )}
        {!isMail && context.error && <Flag danger>{context.error}</Flag>}
        {!isMail && context.data && (
          <Difference
            items={context.data.discrepancies.filter((c) =>
              c.values.some((v) => v.source === row.number),
            )}
          />
        )}
        {sheets.map((file) => (
          <SheetPanel
            key={file.id + "-" + row.version}
            path={path}
            file={file}
            mail={isMail}
            editable={edit && !changed}
            values={values}
            edited={dirty || changed}
            checked={checkedSheets.includes(file.loadsheet!.digest)}
            onCheck={(v) =>
              checkSheets((old) =>
                v ? [...old, file.loadsheet!.digest] : old.filter((d) => d !== file.loadsheet!.digest),
              )
            }
            apply={(chosen) => {
              set({ ...values, ...chosen })
              notice(
                t("已填入验算合计，请核实后保存。", "Calculated totals entered. Review before saving."),
              )
            }}
          />
        ))}
        <div className="duo review-layout">
          <div className="stack">
            {!isMail && row.handoff && (
              <div className="actions">
                <Link className="link" to={row.handoff.to}>
                  {t("客户补件", "Client submission")} · {row.handoff.number} V{row.handoff.revision} ↗
                </Link>
                {row.handoff.case && (
                  <Link className="link" to={row.handoff.case.to}>
                    {t("服务工单", "Service request")} · {row.handoff.case.number} ↗
                  </Link>
                )}
              </div>
            )}
            {isMail && <Journey row={row} />}
            {isMail && <Thread row={row} />}
            <TableNotes rows={row.table_notes} />
            <Card
              title={
                <>
                  <FileText size={17} />
                  {isMail ? t("委托原文", "Original message") : t("单证内容", "Document content")}
                </>
              }
            >
              {image ? (
                <OriginalImage name={row.filename} path={path + "/original"} mime={row.mime} />
              ) : text ? (
                <p className="raw-text">{text}</p>
              ) : (
                <Flag>
                  {t(
                    "未读取到文字。请下载原件核对。",
                    "No text detected. Download the original for review.",
                  )}
                </Flag>
              )}
              {isMail && row.source_name && <div className="file-hash">SHA-256 · {row.source_hash}</div>}
              {!isMail && <div className="file-hash">SHA-256 · {row.checksum}</div>}
            </Card>
            {scans.length > 0 && (
              <Card title={t("本机识别文本", "Local OCR") + " · " + scans.length}>
                <Originals scans={scans} mark={mark} focus={highlight} />
              </Card>
            )}
            {row.scan_review && <ScanRecord report={row.scan_review} />}
            {isMail && row.attachments.length > 0 && (
              <Card
                title={
                  <>
                    <Paperclip size={16} />
                    {t("原始附件", "Attachments")}
                  </>
                }
              >
                <div className="stack">
                  {row.attachments.map((file) => (
                    <AttachmentEvidence
                      key={file.id}
                      row={row}
                      file={file}
                      scan={
                        edit && workspace.vision && !changed
                          ? () => extract("vision", file.id)
                          : undefined
                      }
                      working={extracting}
                    />
                  ))}
                </div>
              </Card>
            )}
            {isMail && !!Object.keys(row.candidates).length && (
              <Card title={t("识别依据", "Sources")}>
                <div className="sources-list">
                  {Object.entries(row.candidates).map(([key, items]) => (
                    <div key={key}>
                      <small>{label(t, key, values.mode)}</small>
                      <div>
                        {items.map((v, i) => (
                          <p key={i}>
                            {describe(t, key, v.value)} <span>{sourceLabel(t, v)}</span>
                            <SourceLine item={v} />
                          </p>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </Card>
            )}
            {!!row.reviewed_by && (
              <Flag>
                {t("复核人", "Reviewed by")} ·{" "}
                {members.find((m) => m.id === row.reviewed_by)?.name || "—"}
              </Flag>
            )}
            {isMail && row.history_setting && (
              <ReuseControl
                mail={row}
                setting={row.history_setting}
                locked={dirty || changed || submit.busy || extracting}
              />
            )}
            {!isMail && archived && (
              <Flag>
                {t("归档原因", "Archived")} · {row.archived_reason}
              </Flag>
            )}
          </div>
          <Card
            title={t("识别与复核", "Extract & review")}
            actions={
              edit && (
                <button
                  className="plain link"
                  disabled={extracting || submit.busy}
                  type="button"
                  onClick={() => reset()}
                >
                  <RotateCcw size={14} />
                  {t("还原", "Reset")}
                </button>
              )
            }
          >
            {edit ? (
              <form className="stack" onSubmit={submit.run}>
                <p className="hint">
                  {t(
                    "自动识别结果仅供核对。请对照原文补齐或更正，确认后再使用。",
                    "Check extracted fields against the source and correct them before use.",
                  )}
                </p>
                {changed && (
                  <Flag danger>
                    {t(
                      "记录已更新。请保留你的修改并点还原以加载最新值。",
                      "The record changed. Keep a copy of your edits, then reset to load the latest values.",
                    )}
                  </Flag>
                )}
                {!isMail && workspace.vision && (image || row.mime === "application/pdf") && (
                  <div className="model-box">
                    <button
                      type="button"
                      className="btn ai"
                      onClick={() => extract("vision")}
                      disabled={extracting || changed || submit.busy}
                    >
                      {extracting ? <Spinner /> : <FileText size={15} />}
                      {t("本机识别文字", "Read text locally")}
                    </button>
                    <small>
                      {t(
                        "在当前部署环境中识别，PDF 最多读取前五页。",
                        "Read within this installation. Up to five PDF pages.",
                      )}
                    </small>
                  </div>
                )}
                {allowModel && (
                  <div className="model-box">
                    <button
                      type="button"
                      className="btn ai"
                      disabled={extracting || changed || submit.busy}
                      onClick={() => extract("external")}
                    >
                      {extracting ? <Spinner /> : <Sparkles size={15} />}
                      {t("请求 AI 提取", "Ask AI to extract")}
                    </button>
                    <small>
                      {t(
                        "点击将向 " +
                          providerTitle(workspace.ai_provider, t) +
                          " 发送本次原文或图片。结果需手动采用。",
                        "Sends this text or image to " +
                          providerTitle(workspace.ai_provider, t) +
                          ". Review suggestions before applying.",
                      )}
                    </small>
                  </div>
                )}
                {failure && <Flag danger>{failure}</Flag>}
                {checks && (
                  <>
                    <ModelEvidence
                      document
                      checks={checks}
                      values={values}
                      baseline={row.fields}
                      pick={(k, v) => set({ ...values, [k]: v })}
                    />
                    <button type="button" className="plain link" onClick={() => setChecks(undefined)}>
                      {t("收起建议", "Hide suggestions")}
                    </button>
                  </>
                )}
                {scans.length > 0 && (
                  <div ref={target}>
                    <ScanOptions
                      comparison={readings}
                      values={values}
                      disabled={changed || extracting || submit.busy}
                      highlight={highlight}
                      pick={pickScan}
                      apply={(picked) => set({ ...values, ...picked })}
                    />
                  </div>
                )}
                {isMail &&
                  (row.client ? (
                    <div>
                      <small>{t("提交客户", "Submitted by")}</small>
                      <p>
                        {row.client.customer} · {row.client.contact}
                      </p>
                    </div>
                  ) : (
                    <CustomerField value={customer} update={choose} />
                  ))}
                {isMail && !customer && row.customer_matches.length > 0 && (
                  <div className="suggestions">
                    <small>
                      {t("发件邮箱匹配到的客户，点击关联", "Matching email. Select a customer to link.")}
                    </small>
                    {row.customer_matches.map((c) => (
                      <button type="button" key={c.id} onClick={() => choose(c.id)}>
                        {c.name} · {c.number}
                        <ArrowRight size={16} />
                      </button>
                    ))}
                  </div>
                )}
                {isMail &&
                  !changed &&
                  !staleRecall &&
                  row.recall &&
                  (!customer || row.recall.customer.id === customer) && (
                    <HistoryHints
                      memory={row.recall}
                      scope={row.history_scope}
                      values={values}
                      apply={applyHistory}
                      undo={undo}
                      chosen={recall?.keys ?? []}
                    />
                  )}
                {isMail && !row.recall && !changed && row.history_scope && (
                  <Coverage scope={row.history_scope} />
                )}
                {isMail && recall && (staleRecall || recall.customer !== customer) && (
                  <Flag danger>
                    {staleRecall
                      ? t(
                          "历史依据已更新。请清除沿用值，按新依据重新核对。",
                          "The history changed. Remove inherited values and review again.",
                        )
                      : t(
                          "客户已变更。请先清除原客户的沿用值。",
                          "The customer changed. Remove values from the previous customer first.",
                        )}
                    <button type="button" className="link" onClick={() => undo(recall.keys)}>
                      {t("清除沿用值", "Remove inherited values")}
                    </button>
                  </Flag>
                )}
                {isMail && row.conflicts.length > 0 && (
                  <div className="review-conflicts">
                    <h3>{t("请核对来源差异", "Resolve source differences")}</h3>
                    {row.conflicts.map((key) => {
                      const selected = values[key] && values[key] === confirmed[key]
                      return (
                        <div key={key}>
                          <h3>
                            {label(t, key, values.mode)}{" "}
                            {selected && (
                              <span className="accent">✓ {describe(t, key, values[key])}</span>
                            )}
                          </h3>
                          <div className="actions">
                            {row.candidates[key].map((v, i) => (
                              <button
                                type="button"
                                key={i}
                                className={
                                  "btn tiny " + (selected && v.value === values[key] ? "primary" : "")
                                }
                                onClick={() => {
                                  set({ ...values, [key]: v.value })
                                  confirm({ ...confirmed, [key]: v.value })
                                }}
                              >
                                {sourceLabel(t, v)} · {describe(t, key, v.value)}
                                {v.line && (
                                  <small>
                                    {t("第 ", "Line ")}
                                    {v.line}
                                    {t(" 行", "")}
                                  </small>
                                )}
                              </button>
                            ))}
                            {values[key] &&
                              !row.candidates[key].some((v) => v.value === values[key]) && (
                                <button
                                  type="button"
                                  className="btn tiny"
                                  onClick={() => confirm({ ...confirmed, [key]: values[key] })}
                                >
                                  {t("采用输入值", "Keep input")} · {describe(t, key, values[key])}
                                </button>
                              )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
                <ReviewFields mail={isMail} data={values} change={set} />
                {(!isMail || sheets.length > 0) && (
                  <label>
                    {t("复核说明", "Review note")}
                    {needNote && <em>*</em>}
                    <textarea
                      name="note"
                      required={needNote}
                      rows={2}
                      maxLength={300}
                      placeholder={
                        sheets.length
                          ? t(
                              "原表有异常或与采用值不一致时，请说明核实经过",
                              "Explain any issue or discrepancy with the sheet totals.",
                            )
                          : t(
                              "空字段复核或改动已复核结果时必填",
                              "Required for empty or corrected reviews",
                            )
                      }
                    />
                  </label>
                )}
                {sheets.length > 0 && (
                  <small className="hint">
                    {t("本次复核已勾选装箱表 ", "Sheets checked for this review ")}
                    {checkedSheets.length} / {sheets.length}
                  </small>
                )}
                {submit.error && <Flag danger>{submit.error}</Flag>}
                <div className="actions">
                  <button
                    className="btn primary"
                    disabled={
                      changed ||
                      submit.busy ||
                      extracting ||
                      staleRecall ||
                      !!(isMail && recall && recall.customer !== customer)
                    }
                    type="submit"
                  >
                    {submit.busy ? <Spinner /> : <Check size={16} />}
                    {t("确认复核", "Confirm review")}
                  </button>
                  {canConvert && (dirty || row.state === "new") && (
                    <small>{t("保存复核结果后可创建报价。", "Confirm review to quote.")}</small>
                  )}
                </div>
              </form>
            ) : (
              <DetailList
                items={Object.entries(row.fields).map(([key, v]) => [
                  label(t, key, row.fields.mode),
                  describe(t, key, v),
                ])}
              />
            )}
          </Card>
        </div>
        {isMail && commercial.includes(workspace.role) && (
          <RelatedCard
            kind="quotes"
            filters={{ enquiry: row.id }}
            allow={false}
            title={t("关联报价", "Linked quotes")}
          />
        )}
      </div>
    </>
  )
}
