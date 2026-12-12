// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ArrowUpRight, Network } from "lucide-react"
import { useLang, useQuery } from "../api"
import type { Phrase } from "./types"
import "./related.css"

type Connection = {
  slug: string
  title: Phrase
  url: string
  more: boolean
  records: { id: number; name: string; to: string; state: Phrase }[]
}

export function RelatedWork({
  scope,
  id,
}: {
  scope: "customers" | "shipments" | "consols" | "containers"
  id: number
}) {
  const { t } = useLang()
  const links = useQuery<Connection[]>("related/" + scope + "/" + id)
  if (links.error)
    return (
      <button type="button" className="btn tiny noprint" onClick={links.retry}>
        {t("重试加载关联作业", "Reload related work")}
      </button>
    )
  if (!links.data?.length) return null
  return (
    <section className="affiliated noprint" aria-label={t("关联作业", "Related work")}>
      <header>
        <Network size={16} />
        {t("关联作业", "Related work")}
      </header>
      {links.data.map((g) => (
        <div key={g.slug}>
          <Link to={g.url}>
            {t(...g.title)} <ArrowUpRight size={13} />
          </Link>
          <div>
            {g.records.map((x) => (
              <Link key={x.id} to={x.to}>
                <b>{x.name}</b>
                {x.state[0] && <span>{t(...x.state)}</span>}
              </Link>
            ))}
            {g.more && (
              <Link className="more" to={g.url}>
                {t("查看全部", "All records")} <ArrowUpRight size={12} />
              </Link>
            )}
          </div>
        </div>
      ))}
    </section>
  )
}
