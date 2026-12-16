// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { useApp, useLang } from "../api"
import { timestamp, leads } from "../labels"
import { failureMessage, stageName } from "../companion/diagnostics"
import { Card } from "../panels"
import { Heading, DetailList } from "../ui"
import type { EventRow } from "../types"
import { text } from "./data"

type Call = NonNullable<EventRow["model_call"]>

export function ModelReceipt({ entry: m, event }: { entry: Call; event: EventRow }) {
  const { t } = useLang()
  const { workspace } = useApp()
  const path: Record<string, [string, string]> = {
    shipment: ["shipments", t("单票", "Shipment")],
    document: ["documents", t("单证", "Document")],
    enquiry: ["inbox", t("客户委托", "Enquiry")],
    supplierpacket: ["payables", t("供应商凭据", "Supplier document")],
    carriernotice: ["carrier-notices", t("承运通知", "Carrier notice")],
  }
  const obj = path[m.source]
  const label = obj ? obj[1] + " #" + m.source_id : t("工作空间", "Workspace")
  return (
    <>
      <Heading
        back="/analytics?report=modeluse"
        title={t("模型调用", "Model request") + " · AI-" + m.id}
        subtitle={text(t, m.purpose)}
      />
      <div className="stack">
        <Card title={text(t, m.status)}>
          {(m.failure || m.diagnostic) && (
            <div className="pf-receipt-issue" role="note">
              <strong>
                {t("失败环节", "Failure stage")} · {stageName(t, m)}
              </strong>
              <p>{failureMessage(t, m)}</p>
            </div>
          )}
          <DetailList
            items={[
              [t("经办人", "Requested by"), m.actor],
              [t("模型版本", "Model version"), m.model],
              [t("实际返回模型", "Served model"), m.served_model || "—"],
              [t("响应耗时", "Elapsed"), m.elapsed_ms == null ? "—" : m.elapsed_ms + " ms"],
              [
                t("输入 / 输出 token", "Input / output tokens"),
                m.usage ? m.usage.input + " / " + m.usage.output : "—",
              ],
              [t("其中读取缓存", "Cached input"), m.usage?.cached?.toString() || "—"],
              [
                t("按费率估算的成本", "Estimated token cost"),
                m.estimate
                  ? m.estimate.currency + " " + m.estimate.amount + " · " + m.estimate.edition
                  : t("缺少计价依据", "Unavailable"),
              ],
              [t("发起时刻", "Started"), timestamp(m.start)],
              [t("结束时刻", "Finished"), m.end ? timestamp(m.end) : "—"],
              [t("提交范围", "Data shared"), text(t, m.scope)],
              [
                t("调用来源", "Source"),
                obj && leads.includes(workspace.role) ? (
                  <Link className="link" to={"/" + obj[0] + "/" + m.source_id}>
                    {label}
                  </Link>
                ) : (
                  label
                ),
              ],
              [t("调用时资料版本", "Source version at request"), String(m.version)],
            ]}
          />
          <p className="muted">
            {t(
              "这里记录模型请求的处理结果。要核对采纳与执行，请查看对应的业务记录。",
              "This record describes the request. Check the related business record for adoption or action.",
            )}
          </p>
        </Card>
        <details className="log-box">
          <summary>
            {t("原始审计记录", "Original audit entry")} · #{event.id}
          </summary>
          <pre className="raw-text">
            {JSON.stringify(
              { event: event.action, actor: event.actor, at: event.created_at, changes: event.changes },
              null,
              2,
            )}
          </pre>
        </details>
      </div>
    </>
  )
}
