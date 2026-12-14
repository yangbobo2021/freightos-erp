// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ListChecks, RotateCw } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { timestamp } from "../labels"
import { nameOf } from "../movement"
import { Card } from "../panels"
import { FormFooter, Load, Modal, useSubmit } from "../ui"
import { reasons, verdicts, type Observation } from "./data"
import { Proof } from "./proof"
import "./results.css"

function Assess({ url, data, close }: { url: string; data: Observation; close: () => void }) {
  const { t } = useLang()
  const { api, refresh, notice } = useApp()
  const last = data.reviews[0]
  const correction = !!last && !last.changed
  const submit = useSubmit(async (form, key) => {
    await api(url + "/assess", {
      key,
      version: data.version,
      data: {
        digest: data.digest,
        verdict: form.get("verdict"),
        reason: form.get("reason"),
        comment: form.get("comment"),
        correction,
      },
    })
    refresh()
    notice(t("已保存本次判断与依据", "Assessment and evidence saved"))
    close()
  })
  return (
    <Modal
      title={correction ? t("更正复盘", "Correct assessment") : t("记录复盘", "Assess outcome")}
      locked={submit.busy}
      close={close}
    >
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <p>
            {data.evidence.plan} ·{" "}
            {t(
              "将保存目前可见的业务结果。仅主管及审计岗位可查阅评价。",
              "Current evidence will be saved. Assessments are visible to leads and auditors.",
            )}
          </p>
          {last && (
            <small>
              {t("上次复盘", "Last assessment")} · {nameOf(t, verdicts, last.verdict)} · {last.comment}
            </small>
          )}
          <div className="duo">
            {[
              { key: "verdict", title: t("实际成效", "Outcome"), options: verdicts },
              { key: "reason", title: t("主要因素", "Main factor"), options: reasons },
            ].map(({ key, title, options }) => (
              <label key={key}>
                {title}
                <select name={key} defaultValue="" required>
                  <option disabled value="">
                    {t("请选择", "Choose")}
                  </option>
                  {Object.entries(options).map(([k, v]) => (
                    <option key={k} value={k}>
                      {t(...v)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          <label>
            {t("依据与下次处理建议", "Evidence and recommendation")}
            <textarea name="comment" minLength={3} maxLength={600} required />
          </label>
          {correction && (
            <label className="effect-confirm">
              <input type="checkbox" required />
              {t(
                "更正同一批业务依据的判断，保留原记录",
                "Correct the judgement for this evidence and preserve the previous review",
              )}
            </label>
          )}
        </div>
        <FormFooter {...submit} close={close} submit={t("保存复盘", "Save assessment")} />
      </form>
    </Modal>
  )
}
export function OutcomeCard({ id, version }: { id: number; version: number }) {
  const { refresh } = useApp()
  const url = "briefs/" + id
  const { data, ...state } = useQuery<Observation>(url + "/results")
  const { t } = useLang()
  const [view, show] = useState<Observation>()
  // Feedback changes the parent version. Results may arrive before the
  // replacement decision, which would otherwise tear down a new form.
  const different = !!data && data.version !== version
  return (
    <Card
      title={
        <>
          <ListChecks size={18} />
          {t("业务成效", "Business outcomes")}
        </>
      }
      actions={
        <>
          <button
            className="icon"
            aria-label={t("更新成效依据", "Refresh evidence")}
            onClick={refresh}
            disabled={state.loading}
          >
            <RotateCw size={16} />
          </button>
          {data?.can_review && (
            <button
              className="btn tiny"
              disabled={different || state.loading}
              onClick={() => show(data)}
            >
              {data.reviews[0] && !data.reviews[0].changed
                ? t("更正复盘", "Correct assessment")
                : t("记录复盘", "Assess outcome")}
            </button>
          )}
        </>
      }
    >
      {data ? (
        <div className="effect-body">
          {different && (
            <small role="status">
              {t("方案版本已变化，请更新成效依据。", "The plan changed. Refresh the evidence.")}
            </small>
          )}
          {data.reviews[0]?.changed && (
            <p className="effect-match watch">
              {t("最近复盘后，业务依据已有变化。", "Evidence changed since the last assessment.")}
            </p>
          )}
          <Proof fact={data.evidence} />
          {data.reviews.map((r) => (
            <article key={r.id} className="effect-review">
              <h3>
                {nameOf(t, verdicts, r.verdict)} · {nameOf(t, reasons, r.reason)}
              </h3>
              <small>
                {r.reviewer} · {timestamp(r.at)}
              </small>
              <p>{r.comment}</p>
              <details>
                <summary>{t("查看当时依据", "View saved evidence")}</summary>
                <Proof fact={r.evidence} />
              </details>
            </article>
          ))}
        </div>
      ) : (
        <Load {...state} />
      )}
      {view && <Assess url={url} data={view} close={() => show(undefined)} />}
    </Card>
  )
}
