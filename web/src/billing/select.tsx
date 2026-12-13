// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ArrowRight, Search } from "lucide-react"
import { Link, useSearchParams } from "react-router-dom"
import { queryString, useApp, useDebounced, useLang, useQuery } from "../api"
import type { Charge, Page } from "../types"
import { Empty, Heading, Load, Modal, Pager } from "../ui"
import { timestamp, money } from "../labels"
import { side, amount, type Group, type Candidate } from "./data"

export type Picked = { group: Candidate; charges: Charge[] }
export function SelectGroup({ choose }: { choose: (x: Picked) => void }) {
  const { t } = useLang(),
    { api } = useApp()
  const [params] = useSearchParams()
  const [q, set] = useState("")
  const [direction, change] = useState("")
  const [page, go] = useState(1)
  const search = useDebounced(q)
  const [loading, lock] = useState(false),
    [error, fail] = useState("")
  const filter = { q: search, direction, shipment: params.get("shipment"), charge: params.get("charge") }
  const groups = useQuery<Page<Candidate>>(
    "bills/candidates?" + queryString({ ...filter, page, limit: 15 }),
  )
  async function select(g: Candidate) {
    if (loading) return
    lock(true)
    fail("")
    try {
      const rows = await api<Page<Charge>>(
        "charges?" +
          queryString({
            ...filter,
            direction: g.direction,
            party: g.party,
            currency: g.currency,
            available: 1,
            limit: 100,
          }),
      )
      if (rows.count === 0 || rows.results.some((x) => x.origin))
        throw Error(t("可用费用已变化，请刷新。", "Available charges have changed. Reload first."))
      choose({ group: g, charges: rows.results })
    } catch (e) {
      fail((e as Error).message)
      lock(false)
    }
  }
  return (
    <div className="bill-page">
      <Heading
        title={t("新建账单", "New freight bill")}
        back="/bills"
        subtitle={t(
          "选择结算对象，再核对预估费用。每张账单最多 100 行。",
          "Select an account, then review up to 100 charges per bill.",
        )}
      />
      <section className="card">
        <div className="card-header">
          <h2>{t("待组单费用", "Unbilled charges")}</h2>
          <div className="actions">
            <label className="find">
              <Search size={16} />
              <input
                value={q}
                aria-label={t("查找未开费用", "Find unbilled charges")}
                placeholder={t("往来单位、单票号、费用项", "Party, job or item")}
                type="search"
                onChange={(e) => {
                  set(e.target.value)
                  go(1)
                }}
              />
            </label>
            <select
              value={direction}
              onChange={(e) => {
                change(e.target.value)
                go(1)
              }}
              aria-label={t("收付方向", "Side")}
            >
              <option value="">{t("应收和应付", "Both sides")}</option>
              {["AR", "AP"].map((v) => (
                <option key={v} value={v}>
                  {side(v, t)}
                </option>
              ))}
            </select>
          </div>
        </div>
        {(filter.shipment || filter.charge) && (
          <Link className="bill-scope" to="/bills/new">
            {t("已按来源筛选，查看全部费用", "Filtered by source · Browse all")} <ArrowRight size={14} />
          </Link>
        )}
        {error && (
          <p role="alert" className="negative card-body">
            {error}
          </p>
        )}
        {!groups.data || groups.error ? (
          <Load {...groups} />
        ) : (
          <>
            {!groups.data.results.length ? (
              <Empty
                action={
                  <Link className="link" to="/charges">
                    {t("前往费用明细", "View charges")}
                  </Link>
                }
              >
                {t("无匹配的未开费用", "No matching unbilled charges")}
              </Empty>
            ) : (
              <div className="bill-picks">
                {groups.data.results.map((g, i) => (
                  <button
                    key={i}
                    type="button"
                    className="bill-candidate"
                    disabled={loading || groups.loading || search !== q}
                    onClick={() => select(g)}
                  >
                    <span className={"bill-side " + g.direction}>{side(g.direction, t)}</span>
                    <span>
                      <b>{g.party}</b>
                      <small>
                        {t("最早登记", "Oldest entry")} · {timestamp(g.oldest).slice(0, 10)}
                      </small>
                    </span>
                    <span>
                      {g.jobs} {t("票", "jobs")} · {g.count} {t("项", "charges")}
                      <small>
                        {g.terms !== null
                          ? t("账期 " + g.terms + " 天", g.terms + " day terms")
                          : t("按凭据核对", "Check terms")}
                      </small>
                    </span>
                    <span className="numeric">
                      <b>{amount(g.amount, g.currency)}</b>
                      <small>
                        {g.count > 100
                          ? t("先选最近 100 项", "Select latest 100")
                          : t("核对明细", "Review lines")}
                      </small>
                    </span>
                    <ArrowRight size={17} />
                  </button>
                ))}
              </div>
            )}
            <Pager page={page} total={groups.data.count} onPage={go} limit={15} />
          </>
        )}
      </section>
    </div>
  )
}

export function MoreCharges({
  group,
  selected,
  add,
  close,
  restore,
}: {
  group: Group
  selected: number[]
  add: (items: Charge[]) => void
  close: () => void
  restore: { key: number; label: string; onClick: () => void }[]
}) {
  const { t } = useLang()
  const [q, set] = useState(""),
    [page, go] = useState(1)
  const [extra, select] = useState<Charge[]>([])
  const source = useQuery<Page<Charge>>(
    "charges?" +
      queryString({
        party: group.party,
        direction: group.direction,
        currency: group.currency,
        q: useDebounced(q),
        limit: 15,
        page,
        available: 1,
      }),
  )
  return (
    <Modal title={t("添加同组费用", "Add charges")} close={close}>
      <div className="bill-add">
        <strong>
          {group.party} · {group.direction} · {group.currency}
        </strong>
        {restore.map((r) => (
          <button key={r.key} type="button" className="link" onClick={r.onClick}>
            {t("恢复", "Restore")} · {r.label}
          </button>
        ))}
        <label className="find">
          <Search size={15} />
          <input
            type="search"
            aria-label={t("费用搜索", "Find charges")}
            placeholder={t("搜索单票、费用", "Shipment or charge")}
            value={q}
            onChange={(e) => {
              set(e.target.value)
              go(1)
            }}
          />
        </label>
        {!source.data ? (
          <Load {...source} />
        ) : (
          <>
            {!source.data.count && <Empty>{t("没有更多可用费用", "No more available charges")}</Empty>}
            <div className="bill-options">
              {source.data.results.map((c) => {
                const locked = selected.includes(c.id),
                  checked = locked || extra.some((z) => z.id === c.id)
                return (
                  <label key={c.id}>
                    <input
                      type="checkbox"
                      disabled={locked || (!checked && selected.length + extra.length >= 100)}
                      checked={checked}
                      onChange={(e) =>
                        select(e.target.checked ? [...extra, c] : extra.filter((z) => z.id !== c.id))
                      }
                    />
                    <span>
                      {c.item}
                      <small>
                        {c.shipment_number} · {c.number}
                      </small>
                    </span>
                    <b>{money(c.amount, c.currency)}</b>
                  </label>
                )
              })}
            </div>
            <Pager page={page} limit={15} total={source.data.count} onPage={go} />
          </>
        )}
      </div>
      <div className="form-footer">
        <button
          type="button"
          className="btn primary"
          disabled={!extra.length}
          onClick={() => {
            add(extra)
            close()
          }}
        >
          {t("加入账单", "Add to bill")} · {extra.length}
        </button>
      </div>
    </Modal>
  )
}
