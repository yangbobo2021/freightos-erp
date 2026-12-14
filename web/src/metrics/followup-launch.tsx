// SPDX-FileCopyrightText: 2026 yangbobo2021
import { lazy, Suspense, useState } from "react"
import { LoaderCircle, Sparkles } from "lucide-react"
import { useApp, useLang } from "../api"
import { desk } from "../labels"
import { Modal } from "../ui"
import { signals } from "./followup-source"
import type { Result } from "./data"

const Followups = lazy(() => import("./followups"))
export function ReviewSelection({ report: r }: { report: Result }) {
  const { workspace } = useApp(),
    { t, lang } = useLang()
  const [show, setShow] = useState(false)
  const focus = r.scope.metric === "open_dwell" ? "awaiting" : r.scope.metric
  const names = signals(t)
  const entries = Object.keys(names)
    .filter((k) => !Object.hasOwn(names, focus) || focus === k)
    .map((k) => [k, Number(r.selected.measures[k]?.value || 0)] as const)
    .filter(([, n]) => n > 0)
  if (!desk.includes(workspace.role) || !entries.length) return null
  const close = () => setShow(false)
  return (
    <div className="ar-launch">
      <div>
        <b>{entries.map(([k, n]) => names[k] + " " + n).join(" · ")}</b>
        <p>
          {r.report.key === "service"
            ? t(
                "核对选区内所有分页的进度和凭据。缺少凭据时，实际到离时间仍待确认。",
                "Check milestones across all selected pages. Missing evidence leaves actual movement times unconfirmed.",
              )
            : t(
                "逐票核对全部选中明细的货量缺项，同一票合并跟进。",
                "Check all selected pages for cargo gaps. Missing fields on one job are grouped together.",
              )}
        </p>
      </div>
      <button className="btn ai" type="button" onClick={() => setShow(true)}>
        <Sparkles size={15} />
        {t("分析跟进事项", "Review follow-ups")}
      </button>
      {show && (
        <Suspense
          fallback={
            <Modal title={t("逐票跟进", "Job follow-ups")} close={close}>
              <div className="modal-body" role="status">
                <LoaderCircle className="spin" size={18} />
              </div>
            </Modal>
          }
        >
          <Followups key={lang + r.digest} report={r} close={close} />
        </Suspense>
      )}
    </div>
  )
}
