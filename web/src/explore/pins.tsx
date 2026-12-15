// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Pin } from "lucide-react"
import { Link } from "react-router-dom"
import { useQuery, useLang } from "../api"

export default function Pins() {
  const { t } = useLang()
  const data = useQuery<{ results: { uid: string; title: string }[] }>("views/library?pinned=1").data
  if (!data?.results.length) return null
  return (
    <section
      aria-label={t("固定视图", "Pinned views")}
      className="actions"
      style={{ flexWrap: "wrap", justifyContent: "flex-start" }}
    >
      <strong>{t("常用视图", "Pinned views")}</strong>
      {data.results.map((x) => (
        <Link className="btn" style={{ maxWidth: "100%" }} key={x.uid} to={"/explore?saved=" + x.uid}>
          <Pin size={14} />
          <span className="truncate">{x.title}</span>
        </Link>
      ))}
    </section>
  )
}
