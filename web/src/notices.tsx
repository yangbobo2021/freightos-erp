// SPDX-FileCopyrightText: 2026 yangbobo2021
import { lazy, Suspense, useState } from "react"
import { ArrowUpRight, Mail, Sparkles } from "lucide-react"
import { Link } from "react-router-dom"
import { useLang, useApp } from "./api"
import { ops, day } from "./labels"
import type { Job } from "./types"
import type { Phrase } from "./work/types"
import { Card } from "./panels"

const Draft = lazy(async () => {
  await import("./work/work.css")
  return { default: (await import("./work/action")).Action }
})

export type ContactNotice = {
  id: number
  number: string
  topic: Phrase
  party: string
  audience: Phrase
  state: string
  status: Phrase
  due: string
  reference: string
  revision: number
}

export function PrepareNotice({ id, change = false }: { id: number; change?: boolean }) {
  const { t } = useLang()
  const [show, toggle] = useState(false)
  const {
    workspace: { role },
  } = useApp()
  if (!(ops.includes(role) || role === "service")) return null
  return (
    <>
      <button className="btn" onClick={() => toggle(true)}>
        <Sparkles size={15} />
        {change ? t("核对变更通知", "Prepare change notice") : t("拟写通知", "Prepare notice")}
      </button>
      {show && (
        <Suspense fallback={<small>{t("正在准备…", "Preparing…")}</small>}>
          <Draft
            path="work/dispatch-notices/0"
            step={{ code: "prepare", initial: { shipment: id, topic: change ? "change" : "auto" } }}
            close={() => toggle(false)}
          />
        </Suspense>
      )}
    </>
  )
}

export function Notices({ job, open }: { job: Job; open: boolean }) {
  const { t } = useLang()
  return (
    <Card
      title={
        <>
          <Mail size={17} />
          {t("客户与代理通知", "Customer and agent notices")}
        </>
      }
      actions={
        <>
          <Link to={"/work/dispatch-notices?shipment=" + job.id} className="link">
            {t("查看全部", "All notices")}
          </Link>
          {open && <PrepareNotice id={job.id} />}
        </>
      }
    >
      <div className="stack">
        {job.notices.length ? (
          <div className="carriage-list">
            {job.notices.map((r) => {
              const late = ["sent", "review", "change", "ready"].includes(r.state) && r.due < day()
              return (
                <Link
                  key={r.id}
                  to={"/work/dispatch-notices/" + r.id}
                  data-state={
                    late || r.state === "change"
                      ? "hold"
                      : ["confirmed", "complete"].includes(r.state)
                        ? "done"
                        : r.state
                  }
                >
                  <div>
                    <b>{t(...r.topic)}</b>
                    <small>
                      {r.number} · V{r.revision}
                    </small>
                  </div>
                  <div>
                    <span>{r.party}</span>
                    <small>{t(...r.audience)}</small>
                  </div>
                  <div>
                    <strong>{t(...r.status)}</strong>
                    <small>{r.reference || t("未发出", "Unsent")}</small>
                  </div>
                  <div>
                    {r.due}
                    <small>{late ? t("跟进逾期", "Overdue") : t("跟进期限", "Follow up")}</small>
                  </div>
                  <ArrowUpRight size={16} />
                </Link>
              )
            })}
          </div>
        ) : (
          <p className="hint">
            {t(
              "暂未建立通知。根据本票的订舱、预报、到达或签收进度，为委托客户或指定代理准备一份通知。",
              "No notices yet. Prepare a booking update, pre-alert, arrival or delivery notice for this customer or an authorized agent.",
            )}
          </p>
        )}
        <p className="hint">
          {t(
            "需要附文件时，先复核发给同一收件方的电子交单清单。",
            "For attachments, first approve the electronic pack addressed to the same party.",
          )}{" "}
          <Link className="link" to={"/work/dossiers?shipment=" + job.id}>
            {t("本票交单", "View document packs")} →
          </Link>
        </p>
      </div>
    </Card>
  )
}
