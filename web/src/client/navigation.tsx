// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useRef, useLayoutEffect } from "react"
import { NavLink, useLocation } from "react-router-dom"
import { Grid2X2, ChevronRight } from "lucide-react"
import { useLang } from "../api"
import { Modal } from "../ui"
import "./navigation.css"
type Destination = { to: string; label: [string, string] }

export function Navigation({ menu }: { menu: Destination[] }) {
  const { t, lang } = useLang()
  const { pathname, search } = useLocation()
  function destination(key: string) {
    const path = "/client/" + key
    return pathname.startsWith(path + "/") ? path + search : path
  }
  const nav = useRef<HTMLElement>(null)
  const [expanded, set] = useState(false)
  const options: Destination[] = [
    { to: "home", label: ["客户首页", "Home"] },
    ...menu,
    { to: "access", label: ["我的授权", "Access"] },
  ]
  const groups = [
    [t("常用入口", "Home & account"), ["home", "access"]],
    [t("商务与委托", "Commercial"), ["inquiries", "quotes", "prices", "bookings"]],
    [t("货物与交单", "Operations"), ["jobs", "notices", "packing", "papers", "services"]],
    [t("账务", "Billing"), ["bills", "statements", "receipts"]],
  ] as const
  useLayoutEffect(() => {
    const bar = nav.current
    if (!bar) return
    const update = () => {
      const totalWidth = bar.clientWidth
      const widest = Math.max(
        ...Array.from(bar.querySelectorAll("a span"), (s) => s.getBoundingClientRect().width),
      )
      const slots = Math.max(1, Math.floor(totalWidth / (widest + (lang === "zh" ? 16 : 24))))
      if (slots >= options.length) bar.style.removeProperty("--nav-slot")
      else bar.style.setProperty("--nav-slot", totalWidth / slots + "px")
      const active = bar.querySelector<HTMLElement>('[aria-current="page"]')
      if (active) {
        const box = active.getBoundingClientRect(),
          parent = bar.getBoundingClientRect()
        if (box.left < parent.left || box.right > parent.right)
          bar.scrollLeft += box.left - parent.left - (parent.width - box.width) / 2
      }
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(bar)
    return () => observer.disconnect()
  }, [pathname, lang, options.length])
  return (
    <div className="pn-menu">
      <button
        type="button"
        className="pn-open"
        aria-haspopup="dialog"
        onClick={() => set(true)}
        aria-label={t("全部功能", "All tools")}
        title={t("全部功能", "All tools")}
      >
        <Grid2X2 size={18} />
        <span>{t("全部", "Menu")}</span>
      </button>
      <nav ref={nav} className="portal-nav" aria-label={t("客户功能", "Client tools")}>
        {options.map((v) => (
          <NavLink key={v.to} to={destination(v.to)}>
            <span>{t(...v.label)}</span>
          </NavLink>
        ))}
      </nav>
      {expanded && (
        <Modal title={t("全部功能", "All tools")} close={() => set(false)}>
          <div className="modal-body pn-directory">
            {groups.map(([title, names]) => {
              const group = options.filter((x) => (names as readonly string[]).includes(x.to))
              return group.length ? (
                <section key={title}>
                  <h3>{title}</h3>
                  <div>
                    {group.map((v) => (
                      <NavLink key={v.to} to={destination(v.to)} onClick={() => set(false)}>
                        <span>{t(...v.label)}</span>
                        <ChevronRight size={14} />
                      </NavLink>
                    ))}
                  </div>
                </section>
              ) : null
            })}
          </div>
        </Modal>
      )}
    </div>
  )
}
