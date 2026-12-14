// SPDX-FileCopyrightText: 2026 yangbobo2021
import { lazy, Suspense, useState } from "react"
import { Download, Upload } from "lucide-react"
import { saveBlob, useApp, useLang } from "./api"
import { fields, nouns } from "./labels"
import { Flag, FormFooter, Modal, Spinner, useSubmit } from "./ui"

const RateImport = lazy(() => import("./ratefiles").then((m) => ({ default: m.RateImport })))

type SheetKind = "customers" | "rates"
interface Preview {
  count: number
  invalid: number
  unverified_phones: number[]
  ticket: string
  sample: { row: number; values: Record<string, string | boolean> }[]
  errors: { row: number; message: string }[]
}

function Sample({ preview }: { preview: Preview }) {
  const { t } = useLang()
  const names = ["name", "contact", "email", "terms_days"]
  return (
    <div className="stack">
      {preview.invalid > 0 ? (
        <Flag danger>
          {t(
            "共 " +
              preview.count +
              " 行，其中 " +
              preview.invalid +
              " 行有问题。请修正原文件后重新选择，当前未写入任何数据。",
            preview.invalid +
              " errors in " +
              preview.count +
              " rows. Fix the source file and select it again. Nothing was imported.",
          )}
        </Flag>
      ) : (
        <Flag>
          {t(
            "已校验 " + preview.count + " 行。请确认后再一次性导入。",
            preview.count + " rows validated. Confirm to import the entire batch.",
          )}
        </Flag>
      )}
      {!!preview.unverified_phones?.length && (
        <Flag>
          {t(
            "以下行缺少可确认的电话地区或完整号码，保留原文待核对。",
            "Phone numbers without a confirmed region or complete number are kept as entered. Review rows ",
          )}
          {preview.unverified_phones.slice(0, 30).join(", ")}
          {preview.unverified_phones.length > 30 ? " …" : ""}
        </Flag>
      )}
      {preview.errors.length > 0 && (
        <div className="sheet-errors">
          {preview.errors.map((e) => (
            <p key={e.row}>
              <b>{t("第 " + e.row + " 行", "Row " + e.row)}</b> · {e.message}
            </p>
          ))}
        </div>
      )}
      {preview.sample.length > 0 && (
        <div>
          <p className="hint">{t("有效行预览，最多 15 行。", "Up to 15 valid rows.")}</p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  {names.map((key) => (
                    <th key={key}>{t(...fields[key])}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.sample.map((s) => (
                  <tr key={s.row}>
                    <td>{s.row}</td>
                    {names.map((k) => (
                      <td key={k}>{s.values[k] ?? "—"}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

function ImportForm({ close }: { close: () => void }) {
  const kind = "customers"
  const { api, notice, refresh } = useApp(),
    { t, lang } = useLang()
  const [preview, setPreview] = useState<Preview>()
  const [failure, fail] = useState("")
  const submit = useSubmit(async (form, key) => {
    const file = form.get("file")
    if (!(file instanceof File) || !file.size || file.size > 8 * 1024 * 1024)
      throw Error(t("请选择 8 MB 内的文件。", "Select a file up to 8 MB."))
    form.append("kind", kind)
    if (!preview?.ticket) {
      const result = await api<Preview>("imports/preview", { data: form })
      setPreview(result)
      return
    }
    form.append("ticket", preview.ticket)
    try {
      const result = await api<{ created: number }>("imports", { data: form, key })
      refresh()
      close()
      notice(t("已导入 " + result.created + " 条记录。", "Imported " + result.created + " records."))
    } catch (e) {
      if (e instanceof Error && e.name !== "TypeError") setPreview(undefined)
      throw e
    }
  })
  async function getTemplate() {
    fail("")
    try {
      saveBlob(
        await api<Blob>("imports?kind=" + kind + "&lang=" + lang, { download: true }),
        "portfold-" + kind + ".xlsx",
      )
    } catch (e) {
      fail((e as Error).message)
    }
  }
  return (
    <Modal
      title={t("批量导入", "Import ") + t(...nouns[kind])}
      close={close}
      locked={submit.busy}
      size="large"
    >
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <div>
            <button className="btn" type="button" onClick={getTemplate}>
              <Download size={15} />
              {t("下载 Excel 模板", "Download Excel template")}
            </button>
          </div>
          {failure && <Flag danger>{failure}</Flag>}
          <p className="hint">
            {t(
              "沿用模板首行，绿色列为必填。每批最多 1,000 条，只新增，不覆盖旧记录。",
              "Use the supplied header. Green columns are required. Add up to 1,000 new records without overwriting existing data.",
            )}
          </p>
          <p>
            {t(
              "按客户名称识别重复，账期默认 30 天。",
              "Customer names must be unique. Terms default to 30 days.",
            )}
          </p>
          <label className="upload">
            {t("选择单表 XLSX 或 CSV", "Choose one-sheet XLSX or CSV")} · 8 MB
            <input
              type="file"
              required
              disabled={submit.busy}
              name="file"
              accept=".csv,.xlsx"
              onChange={() => setPreview(undefined)}
            />
          </label>
          {preview && <Sample preview={preview} />}
        </div>
        <FormFooter
          busy={submit.busy}
          error={submit.error}
          close={close}
          submit={
            preview?.ticket
              ? t("确认导入 " + preview.count + " 条", "Import " + preview.count + " records")
              : t("校验并预览", "Validate & preview")
          }
        />
      </form>
    </Modal>
  )
}

export function ImportButton({ kind }: { kind: SheetKind }) {
  const [show, toggle] = useState(false)
  const { t } = useLang()
  return (
    <>
      <button className="btn" onClick={() => toggle(true)}>
        <Upload size={15} />
        {t("批量导入", "Import")}
      </button>
      {show &&
        (kind === "rates" ? (
          <Suspense
            fallback={
              <Modal
                title={t("批量导入运价", "Import rates")}
                close={() => toggle(false)}
                size="rate-files"
              >
                <div className="status-box">
                  <Spinner />
                </div>
              </Modal>
            }
          >
            <RateImport close={() => toggle(false)} />
          </Suspense>
        ) : (
          <ImportForm close={() => toggle(false)} />
        ))}
    </>
  )
}
