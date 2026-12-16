// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowDownRight, ChevronRight, X } from "lucide-react"
import { useLang } from "../api"
import { money } from "../labels"
import { modes, nameOf } from "../movement"
import { losses } from "../sales/data"
import { Empty, Pager } from "../ui"
import { Options } from "./common"
import { groups, channels, type Review, type Measure, type SetFilters } from "./data"

function percent(value: number | null) {
  return value == null ? "—" : value + "%"
}
function Target({ title, m }: { title: string; m: Measure }) {
  const { t } = useLang()
  return (
    <div className="rq-target">
      <div>
        <b>{title}</b>
        <strong>{percent(m.on_time)}</strong>
      </div>
      <progress max={Math.max(m.eligible, 1)} value={m.met} aria-label={title} />
      <small>
        {t("按时", "On time")} {m.met}/{m.eligible} · {t("超时完成", "Late")} {m.late} ·{" "}
        {t("超时未办", "Overdue")} {m.missed}
      </small>
      <small>
        {t("未到期", "Pending")} {m.pending} · {t("无目标", "No target")} {m.unknown} ·{" "}
        {t("结案未记录", "Unrecorded at close")} {m.unrecorded}
      </small>
    </div>
  )
}

export function ReviewPanel({
  data: d,
  params,
  change,
}: {
  data: Review
  params: URLSearchParams
  change: SetFilters
}) {
  const { t } = useLang()
  const x = d.totals,
    segment = params.get("segment")
  const name = (g: Review["groups"][number]) => {
    if (!g.title)
      return d.by === "owner"
        ? t("待认领", "Unassigned")
        : d.by === "loss"
          ? t("未登记流失", "No recorded loss")
          : t("待核实", "Not identified")
    if (d.by === "mode") return nameOf(t, modes, g.key)
    if (d.by === "channel") return nameOf(t, channels, g.key)
    if (d.by === "lane") return nameOf(t, modes, g.key.split("/")[0]) + " · " + g.title
    return g.title
  }
  const metrics = [
    [t("收到询价", "Enquiries"), x.total],
    [t("已出具", "Quoted"), x.quote.recorded],
    [t("接受待转单", "Accepted, pending"), x.accepted],
    [t("成交转单", "Converted"), x.won],
    [t("流失", "Lost"), x.lost],
    [t("成交率", "Win rate"), percent(x.win_rate)],
  ]
  return (
    <section className="rq-review">
      <div className="rq-totals">
        {metrics.map(([l, n]) => (
          <div key={l}>
            <small>{l}</small>
            <b>{n}</b>
          </div>
        ))}
      </div>
      <p className="hint">
        {t(
          "按机构收件日期和当前结果统计，一份询价只计一次。成交率 = 成交转单 ÷（成交转单 + 流失）。",
          "Each enquiry is counted once by receipt date and current outcome. Win rate = converted ÷ (converted + lost).",
        )}{" "}
        {t("在办", "Open")} {x.open} · {t("签约", "Contracts")} {x.contract} · {t("归档", "Archived")}{" "}
        {x.archived} · {t("平均首响", "Mean first response")}{" "}
        {x.avg_minutes == null ? "—" : x.avg_minutes + t(" 分钟", " min")}
      </p>
      <div className="rq-goals">
        <Target title={t("首次响应", "First response")} m={x.reply} />
        <Target title={t("首次报价 · 原目标", "Quote · original target")} m={x.quote} />
        <Target title={t("首次报价 · 当前承诺", "Quote · current target")} m={x.promise} />
      </div>
      <p className="hint">
        {t(
          "按时率仅计算有时限且已完成或已超时在办的询价。内部备注、审批和草稿不计入对客响应。",
          "Timeliness includes completed or overdue open items with targets. Internal notes, approvals and drafts do not count as customer responses.",
        )}
      </p>
      {x.lost > 0 && (
        <div className="rq-losses">
          <div className="actions">
            <ArrowDownRight size={16} />
            <b>{t("已记录的流失原因", "Recorded loss reasons")}</b>
            {Object.entries(x.losses).map(([reason, n]) => (
              <button
                key={reason}
                className="btn tiny"
                aria-pressed={params.get("loss") === reason}
                onClick={() =>
                  change({ loss: params.get("loss") === reason ? "" : reason, segment: "", pattern: "" })
                }
              >
                {nameOf(t, losses, reason)} · {n}
              </button>
            ))}
          </div>
          <p>
            {t("流失询价的末次报价合计", "Last issued offers on lost enquiries")}
            <strong>
              {" "}
              {Object.entries(x.quoted)
                .map(([code, v]) => code + " " + money(v, code))
                .join(" · ") || "—"}
            </strong>
          </p>
          <small>
            {t("无可核实报价", "No verified offer")} {x.lost - x.lost_with_quote} ·{" "}
            {t(
              "金额按币种单列，仅供复盘，不代表实际损失。",
              "Currencies shown separately. Quoted value does not establish a financial loss.",
            )}
          </small>
        </div>
      )}
      <div className="rq-controls">
        <h3>{t("分组复盘", "Breakdown")}</h3>
        <select
          aria-label={t("复盘维度", "Group by")}
          value={d.by}
          onChange={(e) => change({ by: e.target.value, segment: "", pattern: "" })}
        >
          <Options words={groups} />
        </select>
        {d.by === "customer" && !segment && (
          <button
            className="btn tiny"
            aria-pressed={!!d.pattern}
            onClick={() => change({ pattern: d.pattern ? "" : "repeat" })}
          >
            {t("筛出高频低成交", "Frequent, low conversion")}
          </button>
        )}
        {segment && (
          <button className="link plain" onClick={() => change({ segment: "" })}>
            <X size={14} />
            {t("取消分组限定", "Remove group filter")}
          </button>
        )}
      </div>
      {d.pattern && (
        <p className="hint">
          {t(
            "仅筛选分组表。已识别客户中，询价至少 3 份、有结论至少 2 份，成交率低于三分之一。",
            "Group table only. Identified clients with at least three enquiries, two outcomes and a win rate below one third.",
          )}{" "}
          {d.group_count} / {d.all_groups}
        </p>
      )}
      {d.groups.length > 0 ? (
        <div className="rq-breakdown">
          <div className="rq-group rq-cols">
            {[
              nameOf(t, groups, d.by),
              t("询价", "Total"),
              t("在办", "Open"),
              t("超时", "Overdue"),
              t("出具", "Quoted"),
              t("转单", "Won"),
              t("流失", "Lost"),
              t("成交率", "Win rate"),
            ].map((label) => (
              <span key={label}>{label}</span>
            ))}
          </div>
          {d.groups.map((g) => (
            <button
              className="rq-group"
              key={g.key}
              aria-label={t("查看组内询价", "View group") + " · " + name(g)}
              onClick={() => change({ segment: g.key, pattern: "" })}
            >
              <b>{name(g)}</b>
              {[
                [t("询价", "Total"), g.total],
                [t("在办", "Open"), g.open],
                [t("超时", "Overdue"), g.overdue],
                [t("出具", "Quoted"), g.quote.recorded],
                [t("转单", "Won"), g.won],
                [t("流失", "Lost"), g.lost],
                [t("成交率", "Win rate"), percent(g.win_rate)],
              ].map(([label, v]) => (
                <span key={label}>
                  <small>{label}</small>
                  {v}
                </span>
              ))}
              <ChevronRight size={15} />
            </button>
          ))}
        </div>
      ) : (
        <Empty>{t("当前没有匹配的分组。", "No groups matched.")}</Empty>
      )}
      {d.group_count > d.group_size && (
        <Pager
          page={d.group_page}
          total={d.group_count}
          limit={d.group_size}
          onPage={(p) => change({ group_page: String(p) })}
        />
      )}
    </section>
  )
}
