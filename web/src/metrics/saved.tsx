// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Bookmark, ChevronRight, Pencil, Plus, Trash2 } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { DownloadButton, FormFooter, Load, Modal, useSubmit } from "../ui"
import { roles } from "../labels"
import type { Role } from "../types"
import {
  type Attr,
  type Report,
  type Result,
  text,
  interval,
  selectedCaption,
  useTitles,
  measure,
} from "./data"
import "./saved.css"

type Starter = { title: string; window: string; params: Attr }
type Saved = Starter & {
  id: number
  version: number
  author: string
  audience: Role | ""
  active: boolean
  can_edit: boolean
}
type Directory = {
  presets: Starter[]
  roles: Role[]
  may_save: boolean
  windows: Attr
  results: Saved[]
}
type Intent = { action: "create" } | { action: "update" | "archive"; item: Saved }
type Props = { data?: Result; reports: Report[]; apply: (params: Attr) => void }

function description(reports: Report[], entry: Starter, t: ReturnType<typeof useLang>["t"]) {
  const spec = reports.find((s) => s.key === entry.params.report)
  const name = text(t, spec?.title || entry.params.report)
  const metric = spec?.measures.find((m) => m.key === entry.params.metric)
  return [name, metric ? text(t, metric.title) : "", entry.params.currency].filter(Boolean).join(" · ")
}

function Editor({
  intent: job,
  data: r,
  directory: d,
  close,
  done,
}: {
  intent: Intent
  data?: Result
  directory: Directory
  close: () => void
  done: () => void
}) {
  const { t } = useLang(),
    { api } = useApp(),
    title = useTitles()
  const item = job.action === "create" ? null : job.item
  const archive = job.action === "archive"
  const [who, set] = useState<Role | "">(item?.audience || "")
  const [when, choose] = useState(r?.selection.slice ? "fixed" : item?.window || "fixed")
  const { busy, error, run } = useSubmit(async (form, key) => {
    const body = archive
      ? {}
      : {
          title: form.get("title"),
          window: when,
          audience: who,
          params: { ...r!.scope, ...r!.selection },
        }
    await api("performance/views", {
      data: { ...body, action: job.action, id: item?.id },
      version: item?.version,
      key,
    })
    done()
  })
  return (
    <Modal
      title={
        archive
          ? t("移除视图", "Remove view")
          : item
            ? t("用当前分析更新视图", "Replace with current analysis")
            : t("保存当前视图", "Save current view")
      }
      close={close}
    >
      <form onSubmit={run}>
        <div className="modal-body stack">
          {archive ? (
            <p>
              {t(
                "移除后，以下视图将从常用分析列表中消失。业务单据不会受到影响。",
                "Remove this view from the list. Source records will be retained.",
              )}
              <br />
              <b>{item?.title}</b> · {who ? t(...roles[who]) : t("个人", "Private")}
            </p>
          ) : (
            r && (
              <>
                <label>
                  {t("视图名称", "View name")}
                  <input
                    name="title"
                    maxLength={80}
                    autoFocus
                    required
                    defaultValue={item?.title || ""}
                    placeholder={t("例如，空运进口延迟", "E.g. Delayed inbound air freight")}
                  />
                </label>
                <div className="form-grid">
                  <label>
                    {t("统计期间", "Reporting period")}
                    <select name="window" value={when} onChange={(e) => choose(e.target.value)}>
                      {Object.entries(d.windows)
                        .filter(([k]) => !r.report.snapshot || k !== "next")
                        .map(([k, v]) => (
                          <option value={k} disabled={!!r.selection.slice && k !== "fixed"} key={k}>
                            {text(t, v)}
                          </option>
                        ))}
                    </select>
                  </label>
                  <label>
                    {t("谁可以查看", "Who can see it")}
                    <select
                      name="audience"
                      value={who}
                      onChange={(e) => set(e.target.value as Role | "")}
                      disabled={!d.roles.length}
                    >
                      {!item?.audience && (
                        <option value="">{t("仅自己在本岗位", "Only me in this role")}</option>
                      )}
                      {(!item || item.audience) &&
                        d.roles.map((role) => (
                          <option key={role} value={role}>
                            {t(...roles[role])}
                          </option>
                        ))}
                    </select>
                  </label>
                </div>
                <div className="av-summary">
                  <b>
                    {text(t, r.report.title)} · {text(t, measure(r).title)}
                  </b>
                  <span>
                    {text(t, r.report.dates[r.scope.by])} ·{" "}
                    {when === "fixed"
                      ? interval(r.scope.from_on, r.scope.through)
                      : t("每次按公司当地日期重算", "Recalculate using the local business day")}
                  </span>
                  <span>
                    {t("按", "By ")}
                    {text(t, r.report.dimensions[r.scope.group])} ·{" "}
                    {selectedCaption(r, title, t) || t("全部贡献记录", "All contributors")}
                  </span>
                  {r.finance && (
                    <span>
                      {r.scope.currency} ·{" "}
                      {r.finance.basis
                        ? r.finance.basis.number + " · " + r.scope.valuation_on
                        : t("仅原币", "Native only")}
                    </span>
                  )}
                  {Object.entries(r.scope)
                    .filter(([k, v]) => v && (k === "q" || k.startsWith("f_")))
                    .map(([k, v]) => {
                      const id = k.slice(2)
                      return (
                        <span key={k}>
                          {k === "q" ? t("查找", "Search") : text(t, r.report.dimensions[id])} ·{" "}
                          {k === "q"
                            ? v
                            : title(id, r.facets[id]?.choices.find((x) => x.key === v)?.label || v)}
                        </span>
                      )
                    })}
                </div>
                {who && (
                  <p className="hint">
                    {t(
                      "该岗位能看到视图名称、搜索词及筛选范围。请确认内容适合共享。",
                      "This role will see the view name, search term and filters. Verify they are suitable for sharing.",
                    )}
                  </p>
                )}
                {r.selection.slice && (
                  <small>
                    {t(
                      "已下钻到具体日期，只能保存为固定期间。",
                      "A date drill can only be saved with fixed dates.",
                    )}
                  </small>
                )}
              </>
            )
          )}
        </div>
        <FormFooter
          busy={busy}
          close={close}
          error={error}
          danger={archive}
          submit={
            archive
              ? t("确认移除", "Remove view")
              : item
                ? t("确认更新", "Update view")
                : t("保存视图", "Save view")
          }
        />
      </form>
    </Modal>
  )
}

function Browser({ data: r, reports, apply, close }: Props & { close: () => void }) {
  const { t } = useLang(),
    { workspace, notice } = useApp()
  const directory = useQuery<Directory>("performance/views")
  const d = directory.data
  const [intent, edit] = useState<Intent | null>(null)
  const choose = (entry: Starter) => {
    apply(entry.params)
    close()
  }
  const role = (value: Role | "") => (value ? t(...roles[value]) : t("个人", "Private"))
  if (intent && d)
    return (
      <Editor
        directory={d}
        data={r}
        intent={intent}
        done={() => {
          notice(
            intent.action === "archive"
              ? t("已移除视图", "View removed")
              : t("已保存分析范围", "View saved"),
          )
          edit(null)
          directory.retry()
        }}
        close={() => edit(null)}
      />
    )
  return (
    <Modal title={t("常用分析", "Saved analyses")} close={close} size="large">
      {d ? (
        <div className="modal-body stack av-browser">
          <div className="section-header">
            <h3>
              {role(workspace.role)} · {t("常用视图", "Shortcuts")}
            </h3>
            {d.may_save && r && (
              <button className="btn primary" onClick={() => edit({ action: "create" })}>
                <Plus size={15} />
                {t("保存当前视图", "Save current view")}
              </button>
            )}
          </div>
          <div className="av-shortcuts">
            {d.presets.map((item) => (
              <button key={item.title} onClick={() => choose(item)}>
                <span>{text(t, item.title)}</span>
                <small>
                  {text(t, d.windows[item.window])} ·{" "}
                  {text(t, reports.find((x) => x.key === item.params.report)?.title)}
                </small>
              </button>
            ))}
          </div>
          {([false, true] as const).map((shared) => {
            const list = d.results.filter((e) => !!e.audience === shared)
            if (!list.length && !d.may_save) return null
            return (
              <section key={String(shared)}>
                <h3>{shared ? t("岗位发布", "Role views") : t("我的视图", "My views")}</h3>
                {!list.length && (
                  <p className="hint">
                    {shared
                      ? t("没有可见的岗位视图。", "No published views.")
                      : t(
                          "保存后可直接打开当前筛选与下钻。",
                          "Save a view to reopen filters and drill-downs.",
                        )}
                  </p>
                )}
                {list.map((item) => (
                  <div className="av-row" key={item.id}>
                    <button className="av-open" onClick={() => choose(item)}>
                      <ChevronRight size={16} />
                      <span>
                        <b>{item.title}</b>
                        <small>
                          {description(reports, item, t)} · {text(t, d.windows[item.window])}
                        </small>
                        {shared && (
                          <small>
                            {role(item.audience)} · {item.author}{" "}
                            {!item.active && t("发布人授权已失效", "Author inactive")}
                          </small>
                        )}
                      </span>
                    </button>
                    {item.can_edit && (
                      <>
                        {r && (
                          <button
                            className="icon"
                            aria-label={t("更新视图 ", "Update view ") + item.title}
                            onClick={() => edit({ action: "update", item })}
                          >
                            <Pencil size={16} />
                          </button>
                        )}
                        <button
                          className="icon"
                          aria-label={t("移除视图 ", "Remove view ") + item.title}
                          onClick={() => edit({ action: "archive", item })}
                        >
                          <Trash2 size={16} />
                        </button>
                      </>
                    )}
                  </div>
                ))}
              </section>
            )
          })}
        </div>
      ) : (
        <Load {...directory} />
      )}
    </Modal>
  )
}

export function SavedActions(props: Props) {
  const { t, lang } = useLang()
  const [open, show] = useState(false)
  const r = props.data
  const params = r
    ? new URLSearchParams({ ...r.scope, ...r.selection, export: "xlsx", lang, digest: r.digest })
    : null
  return (
    <>
      <button className="btn" onClick={() => show(true)}>
        <Bookmark size={15} />
        {t("常用分析", "Saved analyses")}
      </button>
      {r && params && (
        <DownloadButton
          path={"performance?" + params}
          name={"Analysis-" + r.report.key + "-" + r.scope.through + ".xlsx"}
          label={t("导出分析", "Export analysis")}
        />
      )}
      {open && <Browser {...props} close={() => show(false)} />}
    </>
  )
}
