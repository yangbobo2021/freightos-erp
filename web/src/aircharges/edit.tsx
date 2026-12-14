// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ArrowRight, FileCheck2, PenLine } from "lucide-react"
import { ApiError, useLang, useApp } from "../api"
import { useSubmit, Spinner } from "../ui"
import { Card } from "../panels"
import {
  type Basis,
  type Page,
  type Preview,
  type Terms,
  type Deal,
  type Version,
  payload,
  initial,
  editValues,
} from "./data"
import { References, Fees } from "./sources"
import { Ratings } from "./form"
import { Comparison } from "./result"

type Props = {
  page: Page
  basis: Basis
  endpoint: string
  exit: () => void
  reload: () => void
  saved: (v: Version) => void
}
export function Editor({ page, basis, endpoint, exit, reload, saved }: Props) {
  const { api, workspace, notice } = useApp()
  const { t } = useLang()
  const [draft, set] = useState<Terms>(() =>
    page.record ? editValues(page.record, basis) : initial(basis, workspace.base_currency),
  )
  const [seen, show] = useState<Preview>()
  const [copy, source] = useState("")
  const [evidence, check] = useState("")
  const [reason, explain] = useState("")
  const [old, stale] = useState(false)
  const [version, remember] = useState(page.signature)
  const changed = version !== page.signature
  function apply(q: Deal) {
    if (q.currency !== draft.currency) {
      notice(
        t(
          "请先切换到报价币种并重新核对金额。",
          "Select the quote currency and check all amounts first.",
        ),
        true,
      )
      return
    }
    const rated = q.kg && q.rate && Number(q.rate) > 0
    set({
      ...draft,
      kg: q.kg || draft.kg,
      method: rated ? "weight" : "flat",
      rate: rated ? q.rate! : "",
      minimum: rated ? q.minimum || "" : "",
      flat: rated ? "" : q.freight,
    })
    source(q.number)
  }
  const inspect = useSubmit(async (_, key) => {
    try {
      const topic = { scope: page.scope.key, signature: page.signature, terms: payload(draft) }
      const review = await api<Preview>(endpoint + "/preview", {
        version: page.version,
        data: topic,
        key,
      })
      show(review)
      window.scrollTo(0, 0)
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) stale(true)
      throw e
    }
  })
  const confirm = useSubmit(async (_, key) => {
    if (!seen || changed || old) return
    try {
      const data = {
        scope: page.scope.key,
        signature: page.signature,
        terms: payload(draft),
        ticket: seen.ticket,
        evidence,
        explanation: reason,
      }
      const r = await api<Version>(endpoint, { version: page.version, data, key })
      saved(r)
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) stale(true)
      throw e
    }
  })
  const wait = inspect.busy || confirm.busy
  const reviewError = old || changed
  const message = seen ? confirm.error : inspect.error
  const alert = reviewError ? (
    <div role="alert" className="ac-alert">
      <p>
        {changed
          ? t(
              "最新依据已载入。已保留输入，请重新勾选核对费用。",
              "Latest sources loaded. Entries kept. Select the charges again.",
            )
          : t(
              "请重新读取依据。输入会保留，需重选费用。",
              "Reload sources. Entries will be kept, and charge selections cleared.",
            )}
      </p>
      {changed ? (
        <button
          type="button"
          className="btn"
          onClick={() => {
            set({ ...draft, charges: [] })
            remember(page.signature)
            show(undefined)
            stale(false)
            source("")
          }}
        >
          {t("重新选取费用", "Review charges again")}
        </button>
      ) : (
        <button
          type="button"
          className="btn"
          onClick={() => {
            show(undefined)
            set({ ...draft, charges: [] })
            source("")
            stale(false)
            reload()
          }}
        >
          {t("更新依据", "Reload sources")}
        </button>
      )}
    </div>
  ) : message ? (
    <p className="negative" role="alert">
      {message}
    </p>
  ) : null
  return (
    <form
      onSubmit={seen ? confirm.run : inspect.run}
      className="stack noprint"
      inert={wait}
      aria-busy={wait}
    >
      {page.latest && (
        <div className="ac-clue">
          {t("正在更正", "Revising")} · {page.latest.number} v{page.latest.edition}
          <button type="button" className="link" onClick={exit} disabled={wait}>
            {t("放弃本次修改", "Discard changes")}
          </button>
        </div>
      )}
      {seen ? (
        <>
          <Comparison facts={seen} />
          <Fees basis={basis} terms={draft} />
          <References basis={basis} />
          <Card title={t("确认当前版本", "Confirm this version")}>
            <div className="ac-proof">
              <label>
                {t("原件或确认凭据", "Source document or confirmation")}
                <input
                  name="evidence"
                  required
                  maxLength={300}
                  value={evidence}
                  onChange={(e) => check(e.target.value)}
                />
              </label>
              <label>
                {t("差异或更正原因", "Reason for difference or revision")}
                {seen.explain ? " *" : ""}
                <textarea
                  name="explanation"
                  maxLength={600}
                  value={reason}
                  onChange={(e) => explain(e.target.value)}
                  required={seen.explain}
                />
              </label>
            </div>
            <p className="ac-foot">
              {t(
                "仅保留核对记录。开账、审批与收付款分开办理。",
                "Save the comparison only. Billing, approval and payment remain separate.",
              )}
            </p>
          </Card>
        </>
      ) : (
        <>
          <References basis={basis} copy={apply} />
          {copy && (
            <div role="status" className="ac-clue">
              {t(
                "已带入报价中的计费资料，请按运单复核。",
                "Rating values copied. Check against the waybill.",
              )}{" "}
              · {copy}
            </div>
          )}
          <Ratings
            terms={draft}
            update={(v) => {
              set(v)
              source("")
            }}
          />
          <Fees basis={basis} terms={draft} select={(charges) => set({ ...draft, charges })} />
        </>
      )}
      {alert}
      <div className="actions ac-submit">
        {seen && (
          <button
            className="btn"
            type="button"
            disabled={wait}
            onClick={() => {
              show(undefined)
              window.scrollTo(0, 0)
            }}
          >
            <PenLine size={15} />
            {t("修改输入", "Edit inputs")}
          </button>
        )}
        <button disabled={wait || reviewError} className="btn primary">
          {wait ? <Spinner /> : seen ? <FileCheck2 size={16} /> : <ArrowRight size={16} />}
          {seen ? t("保存核对件", "Save review") : t("预览费用差异", "Compare charges")}
        </button>
      </div>
    </form>
  )
}
