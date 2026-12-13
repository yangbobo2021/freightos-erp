// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ChevronDown, ChevronUp, FileSpreadsheet, Check, AlertTriangle } from "lucide-react"
import { useSearchParams } from "react-router-dom"
import { useLang, useQuery } from "../api"
import { Card } from "../panels"
import { Flag, Load, Pager } from "../ui"
import type { Attachment } from "../types"
import { Transfer } from "./transfer"
import {
  amounts,
  dims,
  field,
  issue,
  lineLabel,
  measureName,
  type Sheet,
  type Detail,
  type Values,
} from "./data"
import "./sheet.css"

const limit = 12
function Totals({ grid, values }: { grid: Sheet; values: Values }) {
  const { t } = useLang()
  const keys = grid.totals.net != null || grid.reported.net != null ? [...amounts, "net"] : amounts
  return (
    <div className="ls-summary">
      {keys.map((k) => {
        const value = grid.totals[k]
        const mismatch = grid.reported[k] != null && value !== grid.reported[k]
        const pending =
          k !== "net" &&
          values[k] != null &&
          String(values[k]).trim() !== "" &&
          value != null &&
          Number(String(values[k]).replaceAll(",", "")) !== Number(value)
        return (
          <div key={k} className={mismatch || pending ? "ls-warning" : ""}>
            <span>{field(k, t)}</span>
            <strong>{value ?? "—"}</strong>
            <div>
              {grid.reported[k] != null ? (
                <span>
                  {t("原表合计", "Reported")} {grid.reported[k]}
                </span>
              ) : (
                <span>{value == null ? t("资料不全", "Not available") : t("按行汇总", "Row sum")}</span>
              )}
              {pending && (
                <span>
                  {t("当前值", "Current")} {values[k]}
                </span>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}

function Problems({ grid }: { grid: Detail }) {
  const { t } = useLang()
  return (
    <div className="ls-alert">
      <strong>
        <AlertTriangle size={16} />
        {grid.problem_count} {t("处待核实，未自动采用该表合计", "issues to check. Totals not applied.")}
      </strong>
      <ul>
        {grid.problems.map((p, i) => (
          <li key={i}>
            <b>
              {lineLabel(p.row, t)}
              {p.key && " · " + field(p.key, t)}
            </b>
            <span>{issue[p.code] ? t(...issue[p.code]) : p.code}</span>
          </li>
        ))}
      </ul>
      {grid.problem_count > grid.problems.length && (
        <small>{t("仅列前 100 项", "Showing first 100")}</small>
      )}
    </div>
  )
}

function OriginalCells({ grid, row }: { grid: Detail; row: Values }) {
  const { t } = useLang()
  return (
    <dl className="ls-orig">
      {grid.columns.map((col) => (
        <div key={col.index}>
          <dt>
            {col.title} {col.unit && col.unit !== "?" && "· " + measureName(col.unit)}{" "}
            {col.each && !dims.includes(col.key) && t("每件", "per piece")}
          </dt>
          <dd>{row[col.key] || "—"}</dd>
        </div>
      ))}
    </dl>
  )
}

function Rows({ grid, focus }: { grid: Detail; focus: number }) {
  const { t } = useLang()
  const [page, jump] = useState(
    () =>
      Math.floor(
        Math.max(
          0,
          grid.lines.findIndex((x) => x.row === focus),
        ) / limit,
      ) + 1,
  )
  const [all, toggle] = useState(false)
  const start = limit * (page - 1)
  const notes = new Set(grid.problems.map((p) => p.row))
  return (
    <>
      <div className="ls-scope">
        <span>
          {t("原表行号", "Source rows")} {grid.first ?? "—"} – {grid.last ?? "—"}
          {grid.total_row &&
            " · " + t("合计在第 " + grid.total_row + " 行", "Total on row " + grid.total_row)}
        </span>
        <button
          type="button"
          className="plain link"
          onClick={() => toggle((v) => !v)}
          aria-pressed={all}
        >
          {all ? t("仅看换算结果", "Show results only") : t("对照原值", "Compare original cells")}
        </button>
      </div>
      <div className="ls-rows">
        <div className="ls-row ls-column-head">
          <span>{t("行号", "Row")}</span>
          <span>{t("品名 / 包装", "Goods / Packing")}</span>
          <span>{t("单件尺寸 (cm)", "Per piece (cm)")}</span>
          <span>{t("毛重 / 净重 (kg)", "Gross / Net (kg)")}</span>
          <span>{t("体积 (m³)", "Volume (m³)")}</span>
        </div>
        {grid.lines.slice(start, start + limit).map((r) => {
          const v = r.values
          const weight = grid.columns.find((col) => col.key === "weight")
          return (
            <div
              key={r.row}
              className={notes.has(r.row) ? "ls-warning" : focus === r.row ? "ls-focused" : ""}
            >
              <div className="ls-row">
                <strong>#{r.row}</strong>
                <div>
                  <b>{v.goods || v.sku || "—"}</b>
                  <small>
                    {v.packages ?? "—"} {v.package_type || t("件", "packages")}
                    {v.country && " · " + v.country}
                    {v.unit && " · " + t("单元 ", "Unit ") + v.unit}
                  </small>
                </div>
                <div>
                  <small className="ls-narrow">{t("尺寸 (cm)", "Size (cm)")}</small>
                  {dims.some((k) => v[k]) ? dims.map((k) => v[k] ?? "—").join(" × ") : "—"}
                </div>
                <div>
                  <small className="ls-narrow">{t("毛 / 净 kg", "Gross / Net kg")}</small>
                  <b>{v.weight ?? "—"}</b>
                  {v.net != null && " / " + v.net}
                  {weight?.each && (
                    <small>
                      {r.raw.weight} {measureName(weight.unit)} × {v.packages}
                    </small>
                  )}
                </div>
                <div>
                  <small className="ls-narrow">{t("体积", "Volume")} m³</small>
                  <b>{v.volume ?? "—"}</b>
                  {r.cube && (
                    <small>
                      {v.volume === r.cube
                        ? t("按尺寸验算", "Checked size")
                        : t("验算 ", "From size ") + r.cube}
                    </small>
                  )}
                </div>
              </div>
              {(all || focus === r.row || notes.has(r.row)) && <OriginalCells grid={grid} row={r.raw} />}
            </div>
          )
        })}
        {all && grid.total_row && (
          <div className="ls-total">
            <b>
              #{grid.total_row} · {t("原表合计", "Reported total")}
            </b>
            <OriginalCells grid={grid} row={grid.reported_raw} />
          </div>
        )}
      </div>
      {grid.count > limit && <Pager onPage={jump} page={page} total={grid.count} limit={limit} />}
    </>
  )
}

type Props = {
  path: string
  mail: boolean
  file: Attachment
  editable: boolean
  values: Record<string, string>
  edited: boolean
  checked: boolean
  onCheck: (checked: boolean) => void
  apply: (value: Record<string, string>) => void
}

export function SheetPanel({
  path,
  mail,
  file,
  editable,
  values,
  edited,
  checked,
  onCheck,
  apply,
}: Props) {
  const { t } = useLang()
  const [params] = useSearchParams()
  const [show, toggle] = useState(true)
  const query = useQuery<Detail | { loadsheet: Detail }>(
    !show ? null : mail ? path + "/preview?id=" + file.id : path + "/packing",
  )
  const proof = file.loadsheet
  if (!proof?.digest) return null
  const grid = query.data && ("loadsheet" in query.data ? query.data.loadsheet : query.data)
  const valid = grid && grid.digest === proof.digest
  const proposed = Object.fromEntries(
    amounts.filter((k) => proof.totals[k] != null).map((k) => [k, String(proof.totals[k])]),
  )
  return (
    <div className="ls-sheet">
      <Card
        title={
          <>
            <FileSpreadsheet size={18} />
            <span>
              {t("装箱验算", "Packing check")} · {file.filename}
            </span>
          </>
        }
        actions={
          <button type="button" className="btn tiny" onClick={() => toggle(!show)} aria-expanded={show}>
            {show ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
            {show ? t("收起明细", "Hide rows") : t("查看明细", "Show rows")}
          </button>
        }
      >
        <div className="ls-body">
          <div className="ls-scope">
            <strong>
              {proof.sheet} · {proof.count} {t("行明细", "rows")}
            </strong>
            <span className={"ls-chip" + (!proof.usable ? " alert" : "")}>
              {proof.usable ? (
                <>
                  <Check size={14} />
                  {t("已验算", "Calculated")}
                </>
              ) : (
                t("需人工核对", "Check manually")
              )}
            </span>
            {checked && <span>{t("已勾选", "Checked")}</span>}
            <span className="ls-hash">SHA-256 · {proof.checksum.slice(0, 12)}</span>
          </div>
          <Totals grid={proof} values={values} />
          {show &&
            (!grid ? (
              <Load error={query.error} retry={query.retry} />
            ) : !valid ? (
              <Flag danger>{t("原件已变化，请刷新。", "Source has changed. Refresh the page.")}</Flag>
            ) : (
              <>
                {!grid.usable && <Problems grid={grid} />}
                <Rows grid={grid} focus={mail ? 0 : Number(params.get("line"))} />
                {grid.missing.length > 0 && (
                  <small className="ls-missing">
                    {t("转入前须补齐", "Needed for cargo import")} ·{" "}
                    {grid.missing.map((k) => field(k, t)).join(" / ")}
                  </small>
                )}
                {editable && (
                  <div className="ls-use">
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) => onCheck(e.target.checked)}
                      />
                      {t("已核对原件、逐行换算及合计", "I checked the source, conversions and totals")}
                    </label>
                    {grid.usable && (
                      <button type="button" className="btn" onClick={() => apply(proposed)}>
                        {t("填入验算合计", "Use calculated totals")}
                      </button>
                    )}
                  </div>
                )}
                {grid.transfer && (
                  <Transfer check={grid.transfer} grid={grid} edited={edited} path={path} />
                )}
              </>
            ))}
        </div>
      </Card>
    </div>
  )
}
