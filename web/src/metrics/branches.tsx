// SPDX-FileCopyrightText: 2026 yangbobo2021
import { startTransition, useState } from "react"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { ArrowLeft, Download, RefreshCw, SlidersHorizontal, Sparkles } from "lucide-react"
import { queryString, saveBlob, useApp, useLang, useQuery } from "../api"
import { roles, timestamp } from "../labels"
import { Empty, Flag, FormFooter, Heading, Load, Modal, Spinner, useSubmit } from "../ui"
import { interval, text, useTitles, type Attr } from "./data"
import { Conditions, fullName, type Menu, type OfficeReport } from "./offices"
import { Headline, Results, type Target } from "./branch-results"
import "./branches.css"

const resource = "performance/branches?"
type Choose = (id: number) => void
function Confirm({
  data,
  target,
  choose,
  close,
}: {
  data: OfficeReport
  target: Target
  choose: Choose
  close: () => void
}) {
  const { api, workspace, session } = useApp(),
    { t } = useLang()
  const { office, prior } = target
  const navigate = useNavigate()
  const switched = office.id !== workspace.id
  const check = useSubmit(async () => {
    const fresh = await api<OfficeReport>(resource + queryString({ ...data.scope, digest: data.digest }))
    const next = fresh.offices.find((w) => w.id === office.id)
    if (!next || !session.workspaces?.some((w) => w.id === office.id && w.role === next.role))
      throw Error(
        t(
          "工作空间或岗位已变化，请刷新页面重新核对。",
          "Office or role changed. Reload this page before continuing.",
        ),
      )
    const detail = (prior ? next.prior : next.to).replace(
      "/analytics?",
      "/analytics/office/" + office.id + "?",
    )
    startTransition(() => {
      navigate(detail, { state: { comparison: queryString({ ...data.scope, focus: office.id }) } })
      if (switched) choose(office.id)
    })
  })
  const dates = prior
    ? interval(data.previous_from, data.previous_through)
    : interval(data.scope.from_on, data.scope.through)
  return (
    <Modal
      size="compact"
      title={
        prior
          ? t("核对上期原报表", "Check previous report")
          : t("核对本期原报表", "Check current report")
      }
      close={close}
      locked={check.busy}
    >
      <form onSubmit={check.run}>
        <div className="modal-body stack">
          <h3>{fullName(office)}</h3>
          <p>
            {t(...roles[office.role])} · {office.zone}
          </p>
          <p>
            {text(t, data.report.title)} · {text(t, data.report.dates[data.scope.by])}
            <br />
            {dates} {data.scope.currency}
          </p>
          {switched && (
            <Flag>
              {t(
                "确认后切换工作空间，其他页面也将使用这个机构。",
                "This will also switch your active workspace for other pages.",
              )}
            </Flag>
          )}
        </div>
        <FormFooter
          busy={check.busy}
          close={close}
          error={check.error}
          submit={switched ? t("切换并核对", "Switch and review") : t("核对明细", "Check records")}
        />
      </form>
    </Modal>
  )
}

function Report({
  data,
  menu,
  choose,
  refresh,
}: {
  data: OfficeReport
  menu: Menu
  choose: Choose
  refresh: () => void
}) {
  const { t, lang } = useLang(),
    { api, ask, workspace } = useApp()
  const [params, update] = useSearchParams()
  const [editing, edit] = useState(false),
    [target, select] = useState<Target>()
  const { report, scope } = data
  const title = useTitles()
  const measure = report.measures.find((m) => m.key === scope.metric)!
  const current = interval(scope.from_on, scope.through),
    before = interval(data.previous_from, data.previous_through)
  const subtitle =
    text(t, report.dates[scope.by]) + " · " + current + (scope.currency ? " · " + scope.currency : "")
  const filters = Object.entries(scope).filter(([key]) => key.startsWith("f_"))
  const exportNow = useSubmit(async () => {
    const blob = await api<Blob>(
      resource + queryString({ ...scope, lang, export: "xlsx", digest: data.digest }),
      { download: true },
    )
    saveBlob(
      blob,
      "portfold-offices-" + scope.report + "-" + scope.metric + "-" + scope.through + ".xlsx",
    )
  })
  function apply(values: Attr) {
    edit(false)
    if (queryString(values) === params.toString()) refresh()
    else update(values)
  }
  return (
    <>
      <Heading
        title={t("分支对照", "Office comparison")}
        subtitle={
          <>
            <span>{subtitle}</span>
            <span>
              {t("上期 ", "Previous ")}
              {before}
            </span>
          </>
        }
        actions={
          <>
            <button
              className="btn ai"
              onClick={() =>
                ask({
                  comparison: {
                    title: t("分支对照", "Office comparison") + " · " + text(t, measure.title),
                    intro: subtitle,
                    context: data.context,
                  },
                  runLocally: true,
                  question: t("哪些分支变化最大？", "Which offices changed most?"),
                })
              }
            >
              <Sparkles size={15} />
              {t("分析变化", "Analyze changes")}
            </button>
            <button className="btn" onClick={() => edit(true)}>
              <SlidersHorizontal size={15} />
              {t("修改范围", "Edit scope")}
            </button>
            <form onSubmit={exportNow.run}>
              <button className="btn" disabled={exportNow.busy}>
                {exportNow.busy ? <Spinner /> : <Download size={15} />}
                {t("导出对照", "Export comparison")}
              </button>
            </form>
            <button className="btn" aria-label={t("刷新对照", "Refresh comparison")} onClick={refresh}>
              <RefreshCw size={15} />
            </button>
          </>
        }
      />
      {exportNow.error && <Flag danger>{exportNow.error}</Flag>}
      <div className="br-tags">
        <span>
          {t("机构", "Offices")} · {data.offices.length}
        </span>
        <span>
          {t("地区", "Regions")} · {data.regions.length}
        </span>
        {filters.map(([name, value]) => {
          const key = name.slice(2)
          const selected = data.facets[key]?.find((v) => v.key === value)
          return (
            <span key={key}>
              {text(t, report.dimensions[key])} · {title(key, selected?.label ?? value)}
            </span>
          )
        })}
        <small>
          {timestamp(data.as_of)} · {workspace.time_zone}
        </small>
      </div>
      <Headline data={data} metric={measure} show={(m) => apply({ ...scope, metric: m.key })} />
      <Results
        data={data}
        metric={measure}
        focus={params.get("focus") || ""}
        country={params.get("country") || ""}
        open={select}
      />
      {editing && (
        <Modal title={t("修改范围", "Edit scope")} size="large" close={() => edit(false)}>
          <Conditions data={data} menu={menu} apply={apply} close={() => edit(false)} />
        </Modal>
      )}
      {target && <Confirm data={data} choose={choose} target={target} close={() => select(undefined)} />}
    </>
  )
}

export default function BranchComparison({ choose }: { choose: Choose }) {
  const { t } = useLang(),
    { workspace } = useApp()
  const [params, update] = useSearchParams()
  const options = new URLSearchParams(params)
  for (const name of ["focus", "country"]) options.delete(name)
  const invalid = ["export", "meta", "lang", "digest"].some((k) => options.has(k))
  const meta = useQuery<Menu>(resource + "meta=1")
  const result = useQuery<OfficeReport>(!invalid && options.size ? resource + options : null)
  const reason = invalid
    ? t("请重新选择机构及比较条件。", "Reselect offices and criteria.")
    : meta.error || result.error
  function refresh() {
    meta.retry()
    result.retry()
  }
  return (
    <div className="br-page">
      <Link className="back" to="/analytics">
        <ArrowLeft size={14} />
        {t("单机构分析", "Single-office analytics")}
      </Link>
      {reason ? (
        <section className="card">
          <Load error={reason} retry={invalid ? undefined : refresh} />
          {options.size > 0 && (
            <div className="br-reset">
              <button
                className="btn"
                onClick={() => {
                  update({})
                  meta.retry()
                }}
              >
                {t("重新选择", "Start over")}
              </button>
            </div>
          )}
        </section>
      ) : meta.loading || result.loading || !meta.data ? (
        <Load />
      ) : result.data ? (
        <Report
          key={result.data.digest}
          data={result.data}
          menu={meta.data}
          choose={choose}
          refresh={refresh}
        />
      ) : (
        <>
          <Heading
            title={t("分支对照", "Office comparison")}
            subtitle={workspace.name + " · " + workspace.time_zone}
          />
          {meta.data.offices.length < 2 ? (
            <Empty>
              {t("当前没有两处可比较的机构。", "Fewer than two eligible offices are available.")}
            </Empty>
          ) : (
            <Conditions menu={meta.data} apply={(v) => update(v)} />
          )}
        </>
      )}
    </div>
  )
}
