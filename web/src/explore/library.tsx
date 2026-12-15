// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import {
  Bookmark,
  History,
  Pin,
  PinOff,
  FolderOpen,
  Archive,
  Copy,
  Lock,
  Users,
  Link2,
  X,
} from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { Load } from "../ui"
import { timestamp } from "../labels"
import { useDesk } from "../companion/view"
import type { View } from "../companion/types"
import type { Answer } from "./data"

type Entry = {
  uid: string
  version: number
  title: string
  kind: string
  mine: boolean
  owner: string
  pinned: boolean
  audience: string
  team?: number
  team_name?: string
  updated_at: string
}
export type Opened = Entry & {
  view: View
  digest: string
  snapshots: { version: number; at: string; digest: string }[]
}
type Directory = {
  results: Entry[]
  office: boolean
  teams: { id: number; name: string; number: string }[]
}
export function loaded(record: Opened, snapshot?: number, shape = record.view): View {
  return { ...shape, route: "/explore", library: { uid: record.uid, version: record.version, snapshot } }
}

export function Library({
  answer,
  current,
  again,
}: {
  answer?: Answer
  current?: Opened
  again: () => void
}) {
  const { api, notice } = useApp(),
    { t } = useLang(),
    { view, go } = useDesk()
  const [menu, show] = useState<"browse" | "create" | "update" | "archive">()
  const [audience, scope] = useState("private"),
    [q, filter] = useState("")
  const [busy, wait] = useState(false),
    [error, fail] = useState("")
  const saved = useQuery<Directory>("views/library")
  const data = saved.data
  const rows =
    data?.results.filter((x) =>
      (x.title + x.owner + (x.team_name || "")).toLowerCase().includes(q.trim().toLowerCase()),
    ) || []
  const edit = menu === "update",
    shot = view.library?.snapshot
  const frozen = answer?.captured
  const pending = !!(current && view.library && current.version !== view.library.version)
  function close() {
    show(undefined)
    fail("")
  }
  function start(editing = false) {
    scope(editing && current ? current.audience : "private")
    show(editing ? "update" : "create")
    fail("")
  }
  function who(x: Entry) {
    return x.audience === "team"
      ? x.team_name
      : x.audience === "office"
        ? t("本机构", "Office")
        : t("仅本人", "Private")
  }
  async function submit(values: object, subject?: Entry) {
    if (busy) return
    wait(true)
    fail("")
    try {
      const result = await api<{ uid: string; version: number }>("views/library", {
        data: { ...values, uid: subject?.uid },
        version: subject?.version,
      })
      saved.retry()
      if ("action" in values && values.action === "archive") {
        go({ route: "/explore", kind: view.kind })
        notice(t("已归档此视图", "View archived"))
      } else if ("action" in values && values.action === "pin") {
        again()
      } else {
        const next = await api<Opened>("views/library/" + result.uid)
        go(loaded(next))
        if (current?.uid === result.uid) again()
        notice(t("已保存视图 · ", "Saved view · ") + next.title)
      }
      close()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const toggle = (x: Entry) => (
    <button
      className="plain link"
      disabled={busy}
      onClick={() => submit({ action: "pin", pinned: !x.pinned }, x)}
    >
      {x.pinned ? <PinOff size={14} /> : <Pin size={14} />}
      {x.pinned ? t("取消固定", "Unpin") : t("固定到工作台", "Pin to overview")}
    </button>
  )
  function open(link: Opened, version?: number) {
    close()
    go(loaded(link, version))
  }
  return (
    <section className="ex-library">
      <div className="ex-line">
        <button
          className="plain ex-folder"
          aria-expanded={menu === "browse"}
          onClick={() => (menu === "browse" ? close() : show("browse"))}
        >
          <FolderOpen size={16} />
          {t("已存视图", "Saved views")} {data?.results.length || ""}
        </button>
        {current && (
          <>
            <strong>{current.title}</strong>
            <small>
              V{current.version} · {who(current)} · {current.owner}
            </small>
          </>
        )}
        <div className="ex-line ex-end">
          {current && (
            <>
              {toggle(current)}
              <button
                className="icon"
                title={t("复制视图链接", "Copy view link")}
                aria-label={t("复制视图链接", "Copy view link")}
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(window.location.href)
                    notice(
                      t(
                        "链接已复制，访问时仍按当前权限核对。",
                        "Link copied. Current access is still required.",
                      ),
                    )
                  } catch {
                    fail(t("请从地址栏复制视图链接。", "Copy the link from your address bar."))
                  }
                }}
              >
                <Link2 />
              </button>
              {current.snapshots.length > 0 && (
                <label className="ex-version">
                  <History size={15} />
                  <select
                    aria-label={t("对照快照", "Snapshot")}
                    value={shot || ""}
                    onChange={(e) => open(current, Number(e.target.value) || undefined)}
                  >
                    <option value="">{t("实时", "Live")}</option>
                    {current.snapshots.map((s) => (
                      <option key={s.version} value={s.version}>
                        {t("快照 ", "Saved ")}V{s.version} · {timestamp(s.at)}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </>
          )}
          {!shot && (
            <button className="btn tiny" disabled={!answer || busy} onClick={() => start(false)}>
              {current ? <Copy size={14} /> : <Bookmark size={14} />}
              {current ? t("另存", "Save as") : t("保存视图", "Save view")}
            </button>
          )}
          {!shot && current?.mine && (
            <>
              <button
                className="btn tiny"
                disabled={!answer || busy || pending}
                onClick={() => start(true)}
              >
                {t("更新与分享", "Update & share")}
              </button>
              <button
                className="icon"
                title={t("归档视图", "Archive view")}
                aria-label={t("归档视图", "Archive view")}
                disabled={busy || pending}
                onClick={() => show("archive")}
              >
                <Archive />
              </button>
            </>
          )}
        </div>
      </div>
      {pending && current && (
        <div className="ex-line">
          {t("保存的定义已变化。", "The saved definition changed.")}
          <button className="plain link" onClick={() => open(current)}>
            {t("载入新版", "Load latest")}
          </button>
        </div>
      )}
      {shot && current && (
        <div className="ex-frozen">
          <div className="ex-line">
            <strong>
              {t("只读快照", "Read-only snapshot")} · V{shot}
            </strong>
            {frozen && <time>{timestamp(frozen.at)}</time>}
            <button className="btn tiny" onClick={() => open(current)}>
              {t("切回实时", "Return to live")}
            </button>
          </div>
          {frozen && (
            <>
              <div className="ex-line">
                <span>
                  {t("当前命中 ", "Now matched ")}
                  {frozen.comparison.counts.matched}
                </span>
                <span>
                  {t("新进入 ", "Added ")}
                  {frozen.comparison.added}
                </span>
                <span>
                  {t("已离开 ", "Removed ")}
                  {frozen.comparison.removed}
                </span>
                <span>
                  {t("有变化 ", "Changed ")}
                  {frozen.comparison.changed}
                </span>
                <code title={frozen.sha256}>SHA-256 · {frozen.sha256.slice(0, 12)}</code>
              </div>
              <small>
                {t(
                  "以下是保存时的查询结果。展开记录核对差异，业务链接打开当前单据。",
                  "Saved results below. Expand a row to review changes. Links open current records.",
                )}
              </small>
            </>
          )}
        </div>
      )}
      {error && (
        <p className="negative" role="alert">
          {error}
        </p>
      )}
      {menu && (
        <div className="ex-shelf">
          <button
            className="icon ex-close"
            onClick={close}
            aria-label={t("收起保存选项", "Close view options")}
          >
            <X />
          </button>
          {!data ? (
            <Load error={saved.error} retry={saved.retry} />
          ) : menu === "browse" ? (
            <>
              <input
                type="search"
                aria-label={t("搜索已存视图", "Search saved views")}
                placeholder={t("按名称、团队或创建人查找", "Find by title, team or creator")}
                value={q}
                onChange={(e) => filter(e.target.value)}
              />
              <div className="ex-library-list">
                {rows.map((x) => (
                  <div key={x.uid}>
                    {x.audience === "private" ? <Lock size={15} /> : <Users size={15} />}
                    <Link
                      className="link"
                      to={"/explore?saved=" + x.uid}
                      onClick={(e) => {
                        if (current?.uid === x.uid) {
                          e.preventDefault()
                          open(current)
                        } else close()
                      }}
                    >
                      {x.title}
                    </Link>
                    <small>
                      {who(x)} · {x.owner} · V{x.version}
                    </small>
                    {toggle(x)}
                  </div>
                ))}
                {!rows.length && (
                  <small>
                    {t(
                      "暂无符合条件的视图。保存后可从这里打开。",
                      "No matching views. Saved views appear here.",
                    )}
                  </small>
                )}
              </div>
            </>
          ) : menu === "archive" && current ? (
            <div className="ex-line">
              <strong>
                {t("归档后，共享链接和工作台入口将停用。", "Archiving retires shared links and pins.")}
              </strong>
              <button
                disabled={busy}
                className="btn destructive"
                onClick={() => submit({ action: "archive", confirm: true }, current)}
              >
                {t("确认归档", "Confirm archive")}
              </button>
            </div>
          ) : (
            <form
              className="ex-form"
              key={menu}
              onSubmit={(e) => {
                e.preventDefault()
                if (!answer) return
                const form = new FormData(e.currentTarget)
                void submit(
                  {
                    action: edit ? "update" : "create",
                    title: form.get("title"),
                    view: answer.view,
                    digest: answer.digest,
                    confirm: true,
                    pinned: form.has("pinned"),
                    keep: form.has("keep"),
                    audience,
                    team: audience === "team" ? Number(form.get("team")) : undefined,
                  },
                  edit ? current : undefined,
                )
              }}
            >
              <label>
                {t("视图名称", "View title")}
                <input
                  autoComplete="off"
                  name="title"
                  required
                  maxLength={100}
                  defaultValue={edit ? current?.title : ""}
                />
              </label>
              <label>
                {t("可见范围", "Access")}
                <select value={audience} onChange={(e) => scope(e.target.value)}>
                  <option value="private">{t("仅本人", "Private")}</option>
                  {data.teams.length > 0 && <option value="team">{t("业务团队", "Team")}</option>}
                  {data.office && (
                    <option value="office">{t("本机构有权成员", "Authorized office members")}</option>
                  )}
                </select>
              </label>
              {audience === "team" && (
                <label>
                  {t("业务团队", "Team")}
                  <select name="team" required defaultValue={edit ? current?.team || "" : ""}>
                    <option value="">{t("选择团队", "Choose a team")}</option>
                    {data.teams.map((x) => (
                      <option key={x.id} value={x.id}>
                        {x.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <div className="ex-line ex-ticks">
                <label>
                  <input type="checkbox" name="keep" />
                  {t("保留当时结果", "Keep result snapshot")}
                </label>
                <label>
                  <input type="checkbox" name="pinned" defaultChecked={edit && current?.pinned} />
                  {t("加入工作台", "Pin to overview")}
                </label>
              </div>
              <button className="btn primary" disabled={busy || !answer}>
                {audience === "private"
                  ? t("确认保存", "Confirm save")
                  : t("确认保存并共享", "Save and share")}
              </button>
              <small>
                {t(
                  "仅保存查询口径及布局。勾选快照会另存全量命中和缺证样本，按所选范围共享。不会共享对话、草稿和选择。",
                  "Saves criteria and layout. Optional snapshots include matches and missing records for this audience. Conversations, drafts and selections stay private.",
                )}
              </small>
            </form>
          )}
        </div>
      )}
    </section>
  )
}
