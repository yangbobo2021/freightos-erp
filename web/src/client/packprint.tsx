// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Printer } from "lucide-react"
import { useLang } from "../api"
import { Code } from "../barcode"
import { useSubmit, Flag } from "../ui"
import { type Pack } from "./packdata"
import { usePortal } from "./runtime"

type Run = { first: number; last: number; revision: number; digest: string }
export function PackageLabels({ item: r, close }: { item: Pack; close: () => void }) {
  const { t } = useLang(),
    { api, grant } = usePortal(),
    [run, set] = useState<Run>()
  const m = r.current!,
    job = r.shipment,
    air = job.mode === "air"
  const [from, start] = useState("1"),
    [to, end] = useState(String(Math.min(200, m.totals.packages)))
  const generate = useSubmit(async (_, key) => {
    const info = await api<Run>("client/packing/" + r.id, {
      version: r.version,
      key,
      data: { first: from, last: to, action: "labels", digest: r.digest, load_version: r.load_version },
    })
    set(info)
  })
  const batch = run?.revision === r.revision && run.digest === r.digest ? run : undefined
  const port = (value: string) => (air ? value.slice(-3) : value)
  return (
    <>
      <form className="portal-sheet pl-tools noprint" onSubmit={generate.run}>
        <h2>
          {t("包件标签", "Piece labels")} · {r.number} V{r.revision}
        </h2>
        <p>
          {t(
            "件号与货代作业记录一致。用于内部交接，交运请另核对承运人要求。每批最多 200 张。",
            "Package IDs match the forwarder’s records. For internal handoffs. Check carrier label requirements separately. Up to 200 per batch.",
          )}
        </p>
        <div className="pl-run">
          <label>
            {t("从件号", "From")}
            <input
              name="first"
              min={1}
              max={m.totals.packages}
              required
              type="number"
              value={from}
              onChange={(e) => {
                start(e.target.value)
                set(undefined)
              }}
            />
          </label>
          <label>
            {t("到件号", "Through")}
            <input
              name="last"
              min={Number(from) || 1}
              max={Math.min(m.totals.packages, (Number(from) || 1) + 199)}
              required
              type="number"
              value={to}
              onChange={(e) => {
                end(e.target.value)
                set(undefined)
              }}
            />
          </label>
          <button className="btn primary" type="submit" disabled={generate.busy}>
            {t("生成标签", "Generate labels")}
          </button>
          {batch && (
            <button className="btn" type="button" onClick={() => window.print()}>
              <Printer size={16} />
              {t("打印标签", "Print labels")}
            </button>
          )}
          <button className="link" type="button" onClick={close}>
            {t("返回箱单", "Back to list")}
          </button>
        </div>
        {generate.error && <Flag danger>{generate.error}</Flag>}
      </form>
      {batch && (
        <div className="pl-labels">
          {Array.from({ length: batch.last - batch.first + 1 }, (_, i) => {
            const n = batch.first + i
            const row = m.lines.find((v) => v.first <= n && n <= v.last)!
            return (
              <section key={n}>
                <header>
                  <b>
                    {air
                      ? job.direct
                        ? "AWB"
                        : "HAWB"
                      : job.direct
                        ? t("直单", "Direct")
                        : t("分单", "House")}{" "}
                    · {job.direct || job.house}
                  </b>
                  <strong>
                    {n} / {m.totals.packages}
                  </strong>
                </header>
                <div>
                  <b>{port(job.origin)}</b> → <strong>{port(job.destination)}</strong>
                </div>
                <b>
                  {job.equipment} #{row.unit} · {row.package_type}
                </b>
                {row.marks && <span>{row.marks}</span>}
                <Code value={job.number + "-" + String(n).padStart(5, "0")} />
                <small>
                  {grant.training && t("培训 · ", "Training · ")}
                  {t("内部件号", "Internal ID")} · {r.number} V{r.revision}
                </small>
              </section>
            )
          })}
        </div>
      )}
    </>
  )
}
