// SPDX-FileCopyrightText: 2026 yangbobo2021
import { providerTitle } from "./companion/model"
import { staff } from "./labels"
import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { ClipboardPlus, ListChecks, Sparkles, ArrowUpRight } from "lucide-react"
import { useApp, useLang } from "./api"
import { Card } from "./panels"
import { Flag, Spinner } from "./ui"
import type { Followup } from "./types"

interface Props {
  items: Followup[]
  close?: () => void
}

function Suggestion({ item, close }: { item: Followup; close?: () => void }) {
  const { open, workspace, members, api } = useApp(),
    { t, lang } = useLang()
  const [busy, toggle] = useState(false)
  const [error, fail] = useState("")
  const navigate = useNavigate()
  const editable = staff.includes(workspace.role)
  const target = "/shipments/" + item.shipment + "?tab=" + item.tab
  const draft = async (remote: boolean) => {
    toggle(true)
    fail("")
    try {
      const text = remote
        ? (
            await api<{ fields: { title: string; notes: string } }>("assist", {
              data: {
                purpose: "followup",
                mode: workspace.ai_provider,
                lang,
                shipment: item.shipment,
                followup: item.key,
              },
            })
          ).fields
        : { title: t(...item.title), notes: item.notes }
      close?.()
      open({
        kind: "tasks",
        stay: true,
        initial: {
          ...text,
          shipment: item.shipment,
          owner: members.find((m) => m.id === item.owner && m.active)?.id,
          followup: item.key,
          due_on: item.due_on,
          priority: item.priority,
        },
        onSave: close ? (row) => navigate("/tasks/" + row.id) : undefined,
      })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      toggle(false)
    }
  }
  return (
    <div className="followup">
      <h3>
        {item.priority === "high" && <i />}
        {t(...item.title)}
      </h3>
      <p>{item.notes}</p>
      <div className="actions">
        {item.task ? (
          <Link className="btn tiny" to={"/tasks/" + item.task} onClick={close}>
            {t("已分派，查看任务", "Open assigned task")}
            <ArrowUpRight size={13} />
          </Link>
        ) : (
          editable && (
            <>
              <button className="btn tiny" disabled={busy} type="button" onClick={() => draft(false)}>
                <ClipboardPlus size={14} />
                {t("安排跟进", "Assign follow-up")}
              </button>
              {workspace.ai && (
                <button
                  className="btn ai tiny"
                  title={t(
                    "向 " + providerTitle(workspace.ai_provider, t) + " 发送该项摘要并拟定内部任务",
                    "Send this summary to " +
                      providerTitle(workspace.ai_provider, t) +
                      " to draft a task",
                  )}
                  disabled={busy}
                  onClick={() => draft(true)}
                >
                  {busy ? <Spinner /> : <Sparkles size={14} />}
                  {t("AI 起草任务", "AI task draft")}
                </button>
              )}
            </>
          )
        )}
        {(item.tab !== "overview" || close) && (
          <Link className="link" onClick={close} to={target}>
            {t("查看依据", "Evidence")}
          </Link>
        )}
      </div>
      {error && <Flag danger>{error}</Flag>}
    </div>
  )
}

export function Followups({ items, close }: Props) {
  const { t } = useLang()
  if (!items?.length) return null
  const rows = items.map((item) => <Suggestion key={item.key} item={item} close={close} />)
  return close ? (
    <div className="followup-chat">{rows}</div>
  ) : (
    <Card
      title={
        <>
          <ListChecks size={17} />
          {t("建议跟进", "Suggested follow-ups")}
          <span className="bubble">{items.length}</span>
        </>
      }
    >
      {rows}
    </Card>
  )
}
