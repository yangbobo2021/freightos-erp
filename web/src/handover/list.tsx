// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { RefreshCw } from "lucide-react"
import { useApp, useLang, useDebounced, useQuery, queryString } from "../api"
import { modes } from "../movement"
import { timestamp, ops } from "../labels"
import { Heading, Pager, Status, Load, Empty } from "../ui"
import type { Page } from "../types"
import { names } from "./scope"
import { statuses, toItem, type Summary } from "./transfer"
import { Sections } from "./sections"

export function Mailbox({ out }: { out: boolean }) {
  const { workspace } = useApp()
  const [params, setParams] = useSearchParams()
  const shipment = params.get("shipment") || ""
  const { t } = useLang()
  const [query, set] = useState(""),
    [page, go] = useState(1),
    [state, pick] = useState("")
  const q = useDebounced(query)
  const { data, ...loading } = useQuery<Page<Summary>>(
    "transfers?" +
      queryString({
        q,
        page,
        shipment,
        direction: out ? "out" : "in",
        state: state === "pending" ? "" : state,
        pending: state === "pending" ? 1 : undefined,
      }),
  )
  return (
    <>
      <Heading
        title={t("机构交接", "Office transfers")}
        subtitle={[workspace.name, workspace.code, workspace.country].filter(Boolean).join(" · ")}
        actions={
          out &&
          ops.includes(workspace.role) && (
            <Link className="btn primary" to="/handover">
              {t("选择授权并制单", "Select a connection")}
            </Link>
          )
        }
      />
      <div className="stack">
        <Sections />
        <section className="card">
          <div className="xl-tools">
            <h2>{out ? t("发件箱", "Outbox") : t("收件箱", "Inbox")}</h2>
            {shipment && (
              <button
                className="btn tiny"
                onClick={() => {
                  setParams({})
                  go(1)
                }}
              >
                {t("仅看关联单票 · 清除", "Linked job only · Clear")}
              </button>
            )}
            <input
              type="search"
              placeholder={t("交接号、业务号、机构或回执", "Transfer, job, office or receipt")}
              value={query}
              aria-label={t("搜索交接", "Search transfers")}
              onChange={(e) => {
                set(e.target.value)
                go(1)
              }}
              maxLength={100}
            />
            <select
              aria-label={t("交接状态", "Transfer status")}
              value={state}
              onChange={(e) => {
                pick(e.target.value)
                go(1)
              }}
            >
              <option value="">{t("全部状态", "All statuses")}</option>
              <option value="pending">
                {out ? t("待复核草稿", "Pending review") : t("待处理新版", "Pending response")}
              </option>
              {Object.entries(statuses)
                .filter(([k]) => out || !["draft", "void"].includes(k))
                .map(([k, l]) => (
                  <option value={k} key={k}>
                    {t(...l)}
                  </option>
                ))}
            </select>
            <button
              className="icon"
              aria-label={t("刷新交接", "Reload transfers")}
              onClick={loading.retry}
            >
              <RefreshCw size={16} />
            </button>
          </div>
          {!data ? (
            <Load {...loading} />
          ) : (
            <>
              {!data.results.length && (
                <Empty>{t("暂无符合条件的交接记录", "No matching transfers")}</Empty>
              )}
              {data.results.map((x) => (
                <article key={x.id} className="xl-line">
                  <div>
                    <div className="xl-route">
                      <Link className="link" to={toItem(x)}>
                        {x.number}
                      </Link>{" "}
                      · v{x.revision}{" "}
                      <Status
                        value={x.state}
                        text={
                          x.released && !x.current
                            ? t("历史版本", "Superseded")
                            : t(...statuses[x.state])
                        }
                      />
                    </div>
                    <h3>{names(x)}</h3>
                  </div>
                  <div>
                    <b>
                      {x.reference} · {t(...modes[x.mode])} · {x.size}
                      {t(" 票", " jobs")}
                    </b>
                    <small>
                      {x.released ? timestamp(x.released) : t("仅本机构可见", "Private to this office")}
                      {x.receipt && " · " + x.receipt}
                    </small>
                  </div>
                  <div className="actions">
                    <Link to={toItem(x)} className="btn">
                      {t("查看交接", "Review")}
                    </Link>
                  </div>
                </article>
              ))}
              <Pager total={data.count} page={page} onPage={go} />
            </>
          )}
        </section>
      </div>
    </>
  )
}
