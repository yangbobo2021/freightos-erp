// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Fragment, useState } from "react"
import { Link } from "react-router-dom"
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  FileSearch,
  ChevronDown,
  ChevronRight,
  ScanSearch,
} from "lucide-react"
import { useApp, useLang } from "../api"
import { costStages } from "../labels"
import { useDesk } from "../companion/view"
import { same, type Pointer, type View } from "../companion/types"
import { Empty, Pager } from "../ui"
import { fmt, pointer, useText, type Answer, type Row, type Update } from "./data"

export function useProof() {
  const { ask } = useApp()
  const { view, change } = useDesk()
  return (ref: Pointer) => {
    change({
      ...view,
      evidence: [{ id: ref.id, kind: ref.kind, ...(ref.version ? { version: ref.version } : {}) }],
    })
    ask()
  }
}
function Proof({ row, data }: { row: Row; data: Answer }) {
  const { t, label, lang, show } = useText(data.fields)
  const onProof = useProof()
  const reasons = new Map<string, string[]>()
  for (const [key, reason] of Object.entries(row.missing)) {
    if (key in row.values || !Object.keys(row.missing).some((k) => k in row.values)) {
      reasons.set(reason, [...(reasons.get(reason) || []), label(key)])
    }
  }
  return (
    <div className="ex-proof">
      <div className="ex-line">
        <strong>{row.number}</strong>
        {row.revision && (
          <span title={row.seal}>
            {t("留存版次", "Revision")} {row.revision} · {row.seal?.slice(0, 12)}
          </span>
        )}
        <button className="plain link" onClick={() => onProof(row)}>
          <FileSearch size={15} />
          {t("原件与变更记录", "Originals and revisions")}
        </button>
      </div>
      {row.comparison && (
        <>
          <strong>
            {row.comparison.status === "excluded"
              ? t("已离开结果", "No longer in results")
              : row.comparison.changed
                ? t("当前结果有变化", "Live facts changed")
                : t("与当前结果一致", "Unchanged")}
          </strong>
          {Object.entries(row.comparison.values).map(([k, [before, after]]) => (
            <p key={k}>
              {label(k)} · <del>{show(k, before, row.values)}</del> →{" "}
              <strong>{show(k, after, row.values)}</strong>
            </p>
          ))}
        </>
      )}
      {row.flagged && (
        <p>
          {t(
            "请核对未处理任务、异常状态或待复核资料。",
            "Check unresolved tasks, exceptions or pending review.",
          )}
        </p>
      )}
      {[...reasons].map(([reason, keys]) => (
        <p className="ex-reason" key={reason}>
          {reason.split("|")[lang === "en" ? 1 : 0]} · {keys.join(" / ")}
        </p>
      ))}
      {row.sources.length > 0 && (
        <div className="ex-source-list">
          {row.sources.map((s, i) => (
            <div key={i}>
              <button className="plain link" onClick={() => onProof(s)}>
                <ScanSearch size={15} />
                {s.number}
              </button>
              {s.side && (
                <>
                  <span>
                    {show("direction", s.side)} ·{" "}
                    {s.stage && costStages[s.stage] ? t(...costStages[s.stage]) : s.stage}
                  </span>
                  <span>
                    {t("金额", "Amount")} {fmt(s.amount, s.currency)}
                  </span>
                  <span>
                    {t("含税额", "Tax")} {fmt(s.tax, s.currency)}
                  </span>
                  {s.estimate != null && (
                    <span>
                      {t("原预估", "Estimate")} {fmt(s.estimate, s.currency)}
                    </span>
                  )}
                </>
              )}
              {s.excerpt && <q>{s.excerpt}</q>}
              {s.page && <span>p. {s.page}</span>}
              {s.when && <time>{s.when}</time>}
              {s.indexed === false && <span>{t("未完整索引", "Partial index")}</span>}
              {s.checksum && <code title={s.checksum}>{s.checksum.slice(0, 14)}</code>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
function Cells({ row, data, card }: { row: Row; data: Answer; card?: boolean }) {
  const { label, show, by } = useText(data.fields)
  return (
    <>
      {data.columns.map((k) => {
        const v = row.values[k],
          text = show(k, v, row.values)
        const reason = row.missing[k]
        const value = (
          <span
            className={
              reason
                ? "ex-unknown"
                : v == null || v === ""
                  ? "muted"
                  : k === "stage" || k === "state"
                    ? "ex-status"
                    : ""
            }
            title={reason || String(v ?? "")}
          >
            {text}
          </span>
        )
        return card ? (
          <div key={k}>
            <dt>
              {label(k)}
              {by[k]?.unit === "kg" ? " · kg" : ""}
            </dt>
            <dd>{value}</dd>
          </div>
        ) : (
          <td key={k} className={["integer", "decimal"].includes(by[k]?.type) ? "numeric" : ""}>
            {(k === "number" || k === "code") && row.path ? <Title row={row} /> : value}
          </td>
        )
      })}
    </>
  )
}
function Title({ row }: { row: Row }) {
  return row.path ? (
    <Link className="link" to={row.path}>
      {row.number}
    </Link>
  ) : (
    <strong>{row.number}</strong>
  )
}
export function Records({
  data,
  view,
  update,
  page,
}: {
  data: Answer
  view: View
  update: Update
  page: (n: number) => void
}) {
  const { t, label, by } = useText(data.fields),
    { select } = useDesk()
  const [expanded, toggle] = useState<number>()
  const proof = useProof()
  const sort = view.sort?.[0] || ""
  const selected = (r: Row) => !!view.selected?.some((x) => same(x, r))
  const marked = (r: Row) =>
    r.flagged || r.comparison?.changed || view.highlight?.some((x) => same(x, r))
  const check = (row: Row) => (
    <input
      type="checkbox"
      aria-label={t("选中 ", "Select ") + row.number}
      checked={selected(row)}
      onChange={() => select(pointer(row))}
      disabled={!selected(row) && (view.selected?.length || 0) >= 100}
    />
  )
  const details = (r: Row) => (
    <button
      aria-expanded={expanded === r.id}
      aria-label={t("核对明细 ", "Inspect ") + r.number}
      className="icon"
      onClick={() => toggle(expanded === r.id ? undefined : r.id)}
    >
      {expanded === r.id ? <ChevronDown /> : <ChevronRight />}
    </button>
  )
  const inspect = (r: Row) => (
    <button
      aria-label={t("查看证据 ", "Evidence ") + r.number}
      title={t("查看凭据和版本", "Review original evidence")}
      className="icon"
      onClick={() => proof(r)}
    >
      <FileSearch />
    </button>
  )
  const style = (r: Row) => (selected(r) ? " ex-selected" : "") + (marked(r) ? " ex-flagged" : "")
  if (!data.rows.length)
    return (
      <Empty>
        {data.sample === "missing"
          ? t("没有缺少判断依据的记录。", "No records lacking evidence.")
          : t(
              "没有命中当前条件的记录。可以调整范围或检查缺证样本。",
              "No matches. Adjust the criteria or review missing evidence.",
            )}
      </Empty>
    )
  const identity = data.columns.some((k) => k === "number" || k === "code")
  return (
    <>
      <div className={"ex-records" + (view.layout === "cards" ? " cards" : "")}>
        <div className="ex-grid" tabIndex={0} role="region" aria-label={t("业务明细", "Result table")}>
          <table>
            <thead>
              <tr>
                <th>{t("核对", "Review")}</th>
                {!identity && <th>{t("对象", "Record")}</th>}
                {data.columns.map((k) => {
                  const order =
                    sort.replace(/^-/, "") === k
                      ? sort.startsWith("-")
                        ? "descending"
                        : "ascending"
                      : "none"
                  const Icon =
                    order === "ascending" ? ArrowUp : order === "descending" ? ArrowDown : ArrowUpDown
                  const field = by[k],
                    unit = field?.unit
                  return (
                    <th
                      key={k}
                      aria-sort={order}
                      className={["integer", "decimal"].includes(field?.type) ? "numeric" : ""}
                    >
                      <button
                        className="plain"
                        title={field?.note ? t(...field.note) : k}
                        disabled={!!data.captured || field?.type === "json"}
                        onClick={() =>
                          update({
                            sort: order === "descending" ? [] : [order === "ascending" ? "-" + k : k],
                          })
                        }
                      >
                        {label(k)}
                        {unit &&
                        !unit.includes("currency") &&
                        unit.length < 10 &&
                        unit !== "%" &&
                        !["date", "instant"].includes(field?.type)
                          ? " · " + (unit === "day" ? t("天", "days") : unit)
                          : ""}
                        {field?.type !== "json" && <Icon size={13} />}
                      </button>
                    </th>
                  )
                })}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <Fragment key={r.id}>
                  <tr className={style(r)}>
                    <td>
                      <div className="ex-actions">
                        {check(r)}
                        {details(r)}
                        {inspect(r)}
                      </div>
                    </td>
                    {!identity && (
                      <td>
                        <Title row={r} />
                      </td>
                    )}
                    <Cells row={r} data={data} />
                  </tr>
                  {expanded === r.id && (
                    <tr className="ex-extra">
                      <td colSpan={data.columns.length + (identity ? 1 : 2)}>
                        <Proof row={r} data={data} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
        <div className="ex-cards">
          {data.rows.map((row) => (
            <article className={style(row)} key={row.id}>
              <header>
                {check(row)}
                <Title row={row} />
                {inspect(row)}
                {details(row)}
              </header>
              <dl>
                <Cells row={row} data={data} card />
              </dl>
              {expanded === row.id && <Proof row={row} data={data} />}
            </article>
          ))}
        </div>
      </div>
      <Pager page={data.page} total={data.counts[data.sample]} limit={data.limit} onPage={page} />
    </>
  )
}
export function Scope({ data, switchTo }: { data: Answer; switchTo: (missing: boolean) => void }) {
  const { t } = useLang()
  const c = data.counts
  return (
    <>
      <div className="ex-stats">
        <div>
          <span>{t("全部记录", "In scope")}</span>
          <b>{c.population.toLocaleString()}</b>
        </div>
        <button aria-pressed={data.sample === "matched"} onClick={() => switchTo(false)}>
          <span>{t("命中", "Matches")}</span>
          <b>{c.matched.toLocaleString()}</b>
        </button>
        <button
          aria-pressed={data.sample === "missing"}
          className="ex-warning"
          onClick={() => switchTo(true)}
        >
          <span>{t("缺少依据", "Missing evidence")}</span>
          <b>{c.missing.toLocaleString()}</b>
        </button>
        <div>
          <span>{t("明确不符", "Excluded")}</span>
          <b>{c.excluded.toLocaleString()}</b>
        </div>
      </div>
      {data.sample === "missing" && data.reasons.length > 0 && (
        <div className="ex-reasons">
          {data.reasons.map((x) => (
            <span key={x.reason[0]}>
              {t(...x.reason)} · {x.count}
            </span>
          ))}
        </div>
      )}
    </>
  )
}
