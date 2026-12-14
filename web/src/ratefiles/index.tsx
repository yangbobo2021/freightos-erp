// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState } from "react"
import { ArrowLeft, Check, FileSpreadsheet } from "lucide-react"
import { useLang, useApp } from "../api"
import { DownloadButton, Flag, FormFooter, Modal, useSubmit } from "../ui"
import { type Inspection, type Cargo, type Preview, skipped } from "./data"
import { SourceHistory } from "./history"
import { Mapping } from "./mapping"
import { Lines, Summary } from "./rows"

function SelectFile({ choose }: { choose: (value?: File) => void }) {
  const { t, lang } = useLang()
  return (
    <>
      <label className="upload">
        {t("选择运价 CSV 或 XLSX", "Select a CSV or XLSX rate file")} · 8 MB
        <input
          type="file"
          name="file"
          accept=".csv,.xlsx"
          required
          onChange={(e) => choose(e.currentTarget.files?.[0])}
        />
      </label>
      <section className="rf-template">
        <h3>{t("下载 Excel 模板", "Excel templates")}</h3>
        <div>
          <DownloadButton
            path={"imports?kind=rates&lang=" + lang}
            name="portfold-rates.xlsx"
            label={t("多方式单表", "Single sheet")}
          />
          <p>
            {t(
              "海运、空运、陆运等方式可混排。同行分档用 Buy +45kg、Sell +45kg、Higher +45kg 等列。",
              "Mix transport modes. For breaks in one row add columns such as Buy +45kg, Sell +45kg and Higher +45kg.",
            )}
          </p>
        </div>
        <div>
          <DownloadButton
            path={"imports?kind=rates&template=breaks&lang=" + lang}
            name="portfold-rates-breaks.xlsx"
            label={t("主表和重量档", "Rates and breaks")}
          />
          <p>
            {t(
              "第一张表填写基础运价，第二张表按价目编号逐行列出重量档，最多 5,000 行明细。",
              "Put base rates first. On the second sheet list up to 5,000 weight breaks by line ID.",
            )}
          </p>
        </div>
      </section>
      <p className="hint">
        {t(
          "可直接使用已有表格。首 20 行内选表头，每批最多 1,000 条运价。日期用 YYYY-MM-DD，公式请粘贴为值。确认后保留原件，整批新增普通运价。",
          "Use your own headings within the first 20 rows. Add up to 1,000 general rates. Use YYYY-MM-DD and paste formulas as values. Confirmation stores the original and adds the entire batch.",
        )}
      </p>
    </>
  )
}

function ReviewLines({ data }: { data: Preview }) {
  const { t } = useLang()
  const warnings =
    data.lines.some((l) => l.warnings.length > 0 || (l.trial && "missing" in l.trial)) ||
    skipped(data.layout.tabs).length > 0 ||
    data.layout.tabs.some((x) => x.header > 1)
  return (
    <>
      <Summary data={data} />
      {!!data.invalid && (
        <>
          <Flag danger>
            {t(
              "发现 " + data.invalid + " 项错误，未写入任何运价。请调整列对应或更换文件。",
              data.invalid + " errors. No rates imported. Adjust mappings or replace the file.",
            )}
          </Flag>
          <div className="sheet-errors">
            {data.errors.map((item, i) => (
              <p key={i}>
                <b>
                  {data.layout.tabs[item.sheet - 1]?.name} ·{" "}
                  {t("第 " + item.row + " 行", "Row " + item.row)}
                </b>{" "}
                · {item.message}
              </p>
            ))}
          </div>
        </>
      )}
      {!!data.lines.length && <Lines data={data} />}
      {!data.invalid && (
        <div className="rf-final">
          <p className="hint">
            {data.layout.tabs
              .map(
                (x) =>
                  x.name + " · " + t("从第 " + (x.header + 1) + " 行起", "From row " + (x.header + 1)),
              )
              .join(" / ")}{" "}
            · {data.as_of}
          </p>
          {warnings && (
            <label className="check">
              <input type="checkbox" required />
              {t(
                "已核对读取范围、忽略列及各行提示",
                "I checked the selected rows, skipped columns and notices",
              )}
            </label>
          )}
          <p>
            {t(
              "确认后保留原表，包括忽略的列。价格可被销售团队引用，旧报价和客户协议保持不变。",
              "The archived file includes skipped columns. Sales can use the new rates. Existing quotes and contracts stay unchanged.",
            )}
          </p>
        </div>
      )}
    </>
  )
}

export function RateImport({ close }: { close: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp()
  const [file, choose] = useState<File>()
  const [scan, read] = useState<Inspection>()
  const [selection, change] = useState<string[][]>([])
  const [preview, display] = useState<Preview>()
  const [cargo, setCargo] = useState<Cargo>({})
  const [source, archive] = useState<number>()
  const [error, fail] = useState(""),
    [checking, lock] = useState(false)
  const step = preview ? 2 : scan ? 1 : 0
  const form = useRef<HTMLFormElement>(null)
  useEffect(() => {
    form.current?.closest("dialog")?.scrollTo(0, 0)
  }, [step])
  function pack() {
    if (!file || !file.size || file.size > 8 * 1024 * 1024)
      throw Error(t("请选择 8 MB 内的文件。", "Select a file up to 8 MB."))
    const data = new FormData()
    data.set("kind", "rates")
    data.set("file", file)
    return data
  }
  async function inspect(headers?: number[]) {
    const data = pack()
    if (headers) data.set("headers", JSON.stringify(headers))
    const result = await api<Inspection>("imports/rates/inspect", { data })
    change(
      result.tabs.map((tab, i) =>
        scan && tab.header === scan.tabs[i].header ? selection[i] : tab.fields,
      ),
    )
    read(result)
  }
  async function switchHeaders(next: number[]) {
    lock(true)
    fail("")
    try {
      await inspect(next)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  const submit = useSubmit(async (_, key) => {
    fail("")
    if (!scan) return inspect()
    if (preview && !preview.ticket) {
      display(undefined)
      return
    }
    const data = pack()
    data.set(
      "layout",
      JSON.stringify(scan.tabs.map((tab, i) => ({ header: tab.header, fields: selection[i] }))),
    )
    data.set("trial", JSON.stringify(cargo))
    if (!preview) {
      display(await api<Preview>("imports/preview", { data }))
      return
    }
    data.set("ticket", preview.ticket)
    try {
      const done = await api<{ created: number; source: number }>("imports", { data, key })
      archive(done.source)
      refresh()
      notice(
        t(
          "已导入 " + done.created + " 条运价。",
          "Imported " + done.created + (done.created === 1 ? " rate." : " rates."),
        ),
      )
    } catch (e) {
      if (e instanceof Error && e.name !== "TypeError") display(undefined)
      throw e
    }
  })
  const busy = checking || submit.busy
  if (source) return <SourceHistory close={close} initial={source} />
  return (
    <Modal title={t("批量导入运价", "Import rates")} size="rate-files" close={close} locked={busy}>
      <form
        ref={form}
        onSubmit={submit.run}
        onKeyDown={(e) => {
          if (e.key === "Enter" && e.target instanceof HTMLInputElement && e.target.type === "search")
            e.preventDefault()
        }}
      >
        <fieldset disabled={busy} className="modal-body rf-stack">
          <ol className="rf-progress">
            {[t("选择文件", "File"), t("核对列", "Columns"), t("预览和试算", "Review")].map(
              (word, i) => (
                <li
                  key={i}
                  aria-current={i === step ? "step" : undefined}
                  className={i <= step ? "active" : ""}
                >
                  <span>{step > i ? <Check size={14} /> : i + 1}</span>
                  {word}
                </li>
              ),
            )}
          </ol>
          {scan && (
            <div className="rf-filename">
              <div>
                <FileSpreadsheet size={17} />
                <b>{file?.name}</b>
              </div>
              <div>
                {preview && (
                  <button className="link" type="button" onClick={() => display(undefined)}>
                    <ArrowLeft size={14} />
                    {t("调整列或货量", "Edit columns or cargo")}
                  </button>
                )}
                <button
                  className="link"
                  type="button"
                  onClick={() => {
                    choose(undefined)
                    display(undefined)
                    read(undefined)
                    change([])
                    fail("")
                  }}
                >
                  {t("更换文件", "Replace file")}
                </button>
              </div>
            </div>
          )}
          {preview ? (
            <ReviewLines data={preview} />
          ) : scan ? (
            <Mapping
              scan={scan}
              selection={selection}
              change={change}
              headers={switchHeaders}
              cargo={cargo}
              setCargo={setCargo}
            />
          ) : (
            <SelectFile choose={choose} />
          )}
        </fieldset>
        <FormFooter
          busy={busy}
          error={error || submit.error}
          close={close}
          submit={
            preview
              ? preview.ticket
                ? t(
                    "确认导入 " + preview.count + " 条",
                    "Import " + preview.count + (preview.count === 1 ? " rate" : " rates"),
                  )
                : t("返回核对列", "Back to columns")
              : scan
                ? t("校验并试算", "Validate and rate")
                : t("识别表头", "Read headings")
          }
        />
      </form>
    </Modal>
  )
}
