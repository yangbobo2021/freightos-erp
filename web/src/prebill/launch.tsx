// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Sparkles } from "lucide-react"
import { useNavigate } from "react-router-dom"
import { useApp, useLang } from "../api"
import { finance } from "../labels"
import { amount } from "../billing/data"
import { useSubmit } from "../ui"
import type { Result } from "../metrics/data"
import type { Ref } from "./data"
import "./launch.css"

export function PrepareDelivered({ report: r }: { report: Result }) {
  const { workspace, api, refresh } = useApp(),
    { t, lang } = useLang(),
    go = useNavigate()
  const count = Number(r.selected.measures.pending.value || 0)
  const { run, busy, error } = useSubmit(async (_, key) => {
    const p = await api<Ref>("briefs/prebill", {
      data: { scope: { ...r.scope, ...r.selection }, digest: r.digest, lang },
      key,
    })
    refresh()
    go("/studio/" + p.id)
  })
  if (!count || !finance.includes(workspace.role)) return null
  return (
    <form className="ar-launch" onSubmit={run}>
      <div>
        <b>
          {t("签收待开", "Delivered and unbilled")} · {count} {t("笔", "lines")} ·{" "}
          {amount(r.selected.measures.unbilled.value || "0", r.scope.currency)}
        </b>
        <p>
          {count > 500
            ? t(
                "一次最多研判 500 笔，请按客户或期间缩小范围。",
                "Review up to 500 charges at once. Filter by customer or period.",
              )
            : t(
                "核对当前选中的全部明细，按原币给出制单建议。确认前不占用费用。",
                "Review all selected rows across pages in their original currencies. Nothing is reserved until you confirm.",
              )}
        </p>
      </div>
      <button className="btn ai" disabled={busy || count > 500}>
        <Sparkles size={15} />
        {busy ? t("正在核对", "Checking") : t("分析待开费用", "Review unbilled AR")}
      </button>
      {error && (
        <div role="alert">
          {error}{" "}
          <button className="link" type="button" onClick={refresh}>
            {t("刷新报表", "Refresh report")}
          </button>
        </div>
      )}
    </form>
  )
}
