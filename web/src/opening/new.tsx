// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLayoutEffect, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import { ArrowRight, FileSearch, PenLine, FileSpreadsheet } from "lucide-react"
import { useApp, useLang } from "../api"
import { day } from "../labels"
import { DownloadButton, Heading, Flag, Pager, useSubmit, Spinner } from "../ui"
import {
  type Preview,
  type Kind,
  type Request,
  type Issue,
  resource,
  matches,
  pageTitle,
  href,
  lineTag,
  sheets,
} from "./model"
import { Totals, Control } from "./totals"
import { Lines } from "./manifest"

export function Template({ kind }: { kind: Kind }) {
  const { t, lang } = useLang()
  return (
    <DownloadButton
      path={resource(kind) + "/template?lang=" + lang}
      name={resource(kind) + ".xlsx"}
      label={t("下载模板", "Download template")}
    />
  )
}
function Issues({ list }: { list: Issue[] }) {
  const { t } = useLang()
  const [page, setPage] = useState(1)
  return (
    <section className="card ob-issues" aria-live="polite">
      <div className="card-header">
        <h2>{t("需要修正 " + list.length + " 处", list.length + " issues to correct")}</h2>
      </div>
      <p className="ob-note">
        {t(
          "请在原表中修正，重新选择文件后再预检。本次没有转入记录。",
          "Correct the original file, select it again and check it. No records were imported.",
        )}
      </p>
      <ul>
        {list.slice((page - 1) * 20, page * 20).map((r, i) => (
          <li key={i}>
            <b>
              {r.sheet && (sheets(t)[r.sheet] || r.sheet) + " · "}
              {lineTag(r.row, t)}
            </b>
            <span>{r.message}</span>
          </li>
        ))}
      </ul>
      {list.length > 20 && <Pager page={page} total={list.length} limit={20} onPage={setPage} />}
    </section>
  )
}
type Checked = { data: FormData; preview: Preview }
function Confirm({ record, edit }: { record: Checked; edit: () => void }) {
  const { t } = useLang()
  const { api, refresh, notice } = useApp()
  const navigate = useNavigate()
  const { data, preview } = record
  const { summary, kind } = preview
  const [values, change] = useState<Record<string, string>>({})
  const ok = matches(summary, values, t)
  const { busy, run, error } = useSubmit(async (_, key) => {
    if (!ok) return
    data.set("controls", JSON.stringify(values))
    data.set("ticket", preview.ticket)
    const result = await api<Request>(resource(kind), { data, key })
    refresh()
    notice(t("已交给另一位同事复核", "Submitted for independent review"))
    navigate(href(kind, result.id), { replace: true })
  })
  return (
    <>
      <Totals summary={summary} />
      <form className="stack" onSubmit={run}>
        <Control summary={summary} data={values} change={change} />
        <div className="ob-submit">
          <p>
            {kind === "balances"
              ? t(
                  "批准后才记入未结余额。请交另一位财务人员复核。",
                  "A second finance reviewer must approve these balances before posting.",
                )
              : t(
                  "批准后才生成在办单票。请交另一位主管复核。",
                  "Another manager must approve the handover before creating shipments.",
                )}
          </p>
          <div className="actions">
            <button className="btn" type="button" disabled={busy} onClick={edit}>
              <PenLine size={15} />
              {t("修改资料", "Edit source")}
            </button>
            <button className="btn primary" disabled={busy || !ok} type="submit">
              {busy ? <Spinner /> : <ArrowRight size={16} />}
              {t("提交复核", "Submit for review")}
            </button>
          </div>
          {error && <Flag danger>{error}</Flag>}
        </div>
      </form>
      <Lines source={preview} />
    </>
  )
}
export function Create({ kind }: { kind: Kind }) {
  const { api } = useApp()
  const { t } = useLang()
  const balances = kind === "balances"
  const [record, setRecord] = useState<Checked>()
  const checked = record && !record.preview.invalid
  const results = useRef<HTMLDivElement>(null)
  const start = useRef<HTMLInputElement>(null)
  const editing = useRef(false)
  // Move focus with the form transition, before the user can select another field.
  useLayoutEffect(() => {
    if (record) results.current?.focus()
    else if (editing.current) {
      editing.current = false
      start.current?.focus()
    }
  }, [record])
  const { busy, run, error } = useSubmit(async (data) => {
    const file = data.get("file")
    if (!(file instanceof File) || !file.size || file.size > 8 * 1024 * 1024)
      throw Error(t("请选择一份非空文件，最大 8 MB。", "Choose a nonempty file up to 8 MB."))
    setRecord(undefined)
    const preview = await api<Preview>(resource(kind) + "/preview", { data })
    setRecord({ preview, data })
  })
  function edit() {
    editing.current = true
    setRecord(undefined)
  }
  const help = balances
    ? t(
        "每行一张未结原单，按原币填写原额、已结、抵减与余额。已结清的不导入。",
        "One open bill per row. Enter the original, settled, credited and outstanding amounts in the bill currency. Exclude settled bills.",
      )
    : t(
        "在途单票请用工作簿填写主单和节点，货柜、分段与货物用原业务号关联。CSV 只用于新建阶段的单票。",
        "Use the workbook for in-flight jobs and their masters and milestones. Link containers, legs and cargo by source reference. CSV accepts draft jobs only.",
      )
  return (
    <div className="stack ob">
      <Heading
        title={t("新建交接", "New cutover")}
        back={href(kind)}
        subtitle={pageTitle(kind, t)}
        actions={<Template kind={kind} />}
      />
      <section className="card">
        <div className="card-header">
          <h2>
            <FileSpreadsheet size={17} />
            {t("原始资料", "Source records")}
          </h2>
          <span className="hint">
            {balances
              ? t("每批最多 1,000 张", "Up to 1,000 bills")
              : t("每批最多 100 票", "Up to 100 shipments")}
          </span>
        </div>
        <form
          onSubmit={run}
          onChange={() => {
            if (!checked) setRecord(undefined)
          }}
        >
          <fieldset className="ob-source" disabled={!!checked || busy}>
            <label>
              {t("原系统名称", "Source system")}
              <input
                ref={start}
                name="system"
                required
                maxLength={100}
                placeholder={t("同一来源请使用固定名称", "Use the same name for each batch")}
              />
            </label>
            <label>
              {t("交接基准日", "Cutover date")}
              <input name="cutoff" type="date" required min="1900-01-01" max={day()} />
            </label>
            <label className="full">
              {t("核对依据", "Reconciliation evidence")}
              <input
                name="evidence"
                required
                maxLength={400}
                placeholder={t(
                  "独立报表名称、日期和归档编号",
                  "Report name, date and archive reference",
                )}
              />
            </label>
            <div className="full ob-file">
              <label>
                {t("交接文件", "Cutover file")}
                <input type="file" name="file" accept=".xlsx,.csv" required />
              </label>
              <div>
                <b>XLSX / CSV · 8 MB</b>
                <p>{help}</p>
              </div>
            </div>
          </fieldset>
          {!checked && (
            <div className="ob-submit">
              <p>
                {t(
                  "预检仅读取文件。修改后请重新选择本地文件。",
                  "Checking reads the file only. Re-select your local file after any changes.",
                )}
              </p>
              <button type="submit" className="btn primary" disabled={busy}>
                {busy ? <Spinner /> : <FileSearch size={16} />}
                {t("预检文件", "Check file")}
              </button>
              {error && <Flag danger>{error}</Flag>}
            </div>
          )}
        </form>
      </section>
      {record && (
        <div className="stack ob-results" ref={results} tabIndex={-1}>
          {checked ? <Confirm record={record} edit={edit} /> : <Issues list={record.preview.errors} />}
        </div>
      )}
    </div>
  )
}
