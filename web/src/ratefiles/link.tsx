// SPDX-FileCopyrightText: 2026 yangbobo2021
import { lazy, Suspense, useState } from "react"
import { History, ChevronRight } from "lucide-react"
import { useLang } from "../api"
import type { Rate } from "../types"
import { Modal, Spinner } from "../ui"
import "./link.css"

const SourceHistory = lazy(() => import("./history").then((m) => ({ default: m.SourceHistory })))

export function BatchButton({ source }: { source?: Rate["imported_from"] }) {
  const { t } = useLang(),
    [show, toggle] = useState(false)
  return (
    <>
      <button type="button" className={source ? "rf-source-link" : "btn"} onClick={() => toggle(true)}>
        <History size={16} />
        {source ? (
          <span>
            {t("导入来源", "Imported from")} · {source.source__filename} ·{" "}
            {t("第 " + source.row + " 行", "Row " + source.row)}
          </span>
        ) : (
          t("导入批次", "Import history")
        )}
        {source && <ChevronRight size={15} />}
      </button>
      {show && (
        <Suspense
          fallback={
            <Modal title={t("导入批次", "Import history")} close={() => toggle(false)} size="large">
              <div className="status-box">
                <Spinner />
              </div>
            </Modal>
          }
        >
          <SourceHistory initial={source?.source_id} focus={source?.row} close={() => toggle(false)} />
        </Suspense>
      )}
    </>
  )
}
