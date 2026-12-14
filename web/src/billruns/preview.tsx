// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { useApp, useLang } from "../api"
import { amount } from "../billing/data"
import { Flag, FormFooter, Load, Modal, useSubmit } from "../ui"
import { Fee, Job, Party, Totals } from "./widgets"
import type { Proposal, Run, Selection } from "./data"

export type FromAdvice = {
  plan: { id: number; version: number }
  choice: string
  deferred: number[]
  items: Selection["items"]
}

export function Preview({ input, close }: { input: Selection | FromAdvice; close: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp(),
    go = useNavigate()
  const plan = "plan" in input ? input.plan : null
  const [data, setData] = useState<Proposal>()
  const [failed, fail] = useState("")
  useEffect(() => {
    const c = new AbortController()
    api<Proposal>(plan ? "briefs/" + plan.id + "/preparation" : "bill-runs/preview", {
      data: input,
      signal: c.signal,
      version: plan?.version,
    })
      .then((p) => {
        if (!c.signal.aborted) setData(p)
      })
      .catch((e) => {
        if (!c.signal.aborted) fail(e.message)
      })
    return () => c.abort()
  }, [api, input, plan])
  const { busy, run, error } = useSubmit(async (f, key) => {
    if (!data) return
    if (plan) {
      const result = await api<{ run: number }>("briefs/" + plan.id + "/execute", {
        data: { ...input, digest: data.digest, checked: f.has("checked"), reason: f.get("evidence") },
        key,
        version: plan.version,
      })
      notice(t("已生成草稿，待逐张核对", "Drafts created for individual review"))
      refresh()
      go("/bill-runs/" + result.run)
      return
    }
    const created = await api<Pick<Run, "number" | "id">>("bill-runs", {
      data: {
        ...input,
        digest: data.digest,
        evidence: f.get("evidence"),
        checked: f.has("checked"),
      },
      key,
    })
    notice(t("已创建制单批次 ", "Billing run created · ") + created.number)
    refresh()
    go("/bill-runs/" + created.id)
  })
  const submit = "submit" in input && input.submit
  return (
    <Modal
      size="large"
      locked={busy}
      close={close}
      title={submit ? t("预览并送审", "Preview for review") : t("预览草稿", "Preview drafts")}
    >
      {!data ? (
        <div className="modal-body">
          <Load error={failed} />
          {failed && (
            <button className="btn" onClick={close}>
              {t("返回清单", "Back to list")}
            </button>
          )}
        </div>
      ) : (
        <form onSubmit={run}>
          <div className="modal-body run-review stack">
            <div className="run-lead">
              <h3>{data.office.name}</h3>
              <p>
                {t("制单日", "Issue")} {data.scope.issue_on} · {t("录入截止", "Cutoff")}{" "}
                {data.scope.cutoff}
              </p>
              <p>
                {data.documents.length} {t("张账单", "bills")} · {data.jobs} {t("票业务", "jobs")} ·{" "}
                {data.lines} {t("笔应收", "charges")}
              </p>
              <Totals values={data.totals} expanded />
            </div>
            <div>
              {submit ? (
                <Flag>
                  {data.reviewers > 0
                    ? t(
                        "各张账单需由其他财务或主管分别复核。送审不会登记收入、收款或交付客户。",
                        "A separate reviewer must approve each bill. No revenue, collection or customer delivery is recorded on submission.",
                      )
                    : t(
                        "当前没有其他可复核人员。送审后须先配置独立复核人才能入账。",
                        "No other reviewer is available. A separate reviewer is required before posting.",
                      )}
                </Flag>
              ) : (
                <Flag>
                  {t(
                    "草稿会占用所选费用。可逐张调整、送审或撤销，不会自动入账。",
                    "Drafts reserve these charges. Edit, submit or cancel individually. Nothing is posted yet.",
                  )}
                </Flag>
              )}
              <p className="hint">
                {plan ? t("本次暂留", "Deferred") : t("范围内另有", "Remaining in scope")}{" "}
                {data.remaining}{" "}
                {plan
                  ? t("笔 · 另需核实", "charges · other exceptions")
                  : t("笔未选，其中本页需核实", "charges · unavailable on this page")}{" "}
                {data.blocked_on_page}
              </p>
            </div>
            <div className="run-proposals">
              {data.documents.map((d, i) => (
                <details key={d.key}>
                  <summary>
                    <span>{i + 1}</span>
                    <Party row={d} />
                    <div className="run-value">
                      <strong>{amount(d.amount, d.currency)}</strong>
                      <small>
                        {d.rows.length} {t("笔", "lines")} · {t("内含税", "Tax")}{" "}
                        {amount(d.tax, d.currency)}
                      </small>
                    </div>
                  </summary>
                  {d.rows.map((r) => (
                    <div key={r.id} className="run-preview-line">
                      <Job row={r} />
                      <Fee row={r} />
                      <div className="run-value">
                        <strong>{amount(r.amount, d.currency)}</strong>
                        <small>
                          {t("内含税", "Tax")} {amount(r.tax, d.currency)}
                        </small>
                      </div>
                    </div>
                  ))}
                </details>
              ))}
            </div>
            <label>
              {t("制单依据", "Basis for billing")}
              <textarea
                rows={2}
                required
                name="evidence"
                maxLength={300}
                placeholder={t(
                  "例如，客户对账回签号、结算周期与相关约定",
                  "For example, signed statement reference, period and terms",
                )}
              />
            </label>
            {(submit || plan) && (
              <label className="check">
                <input name="checked" required type="checkbox" />
                {t(
                  "我已核对各张账单的抬头、金额、内含税与账期。",
                  "I checked the parties, amounts, included tax and payment terms on each bill.",
                )}
              </label>
            )}
          </div>
          <FormFooter
            busy={busy}
            close={close}
            submit={submit ? t("确认送审", "Submit for review") : t("生成草稿", "Create drafts")}
            error={error}
          />
        </form>
      )}
    </Modal>
  )
}
