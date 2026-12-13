// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { CloudOff, LockKeyhole, Wifi } from "lucide-react"
import { Locale, useLang } from "../api"
import { timestamp } from "../labels"
import { Brand, Load, useSubmit } from "../ui"
import type { Lang } from "../types"
import { prepare, type RecordBook } from "./book"
import { create, unlock, list, type Label, type Vault } from "./vault"
import Journal from "./journal"
import "../work/work.css"
import "./kit.css"

async function worker() {
  if (!window.isSecureContext || !navigator.serviceWorker || !crypto.subtle || !window.indexedDB)
    throw Error(
      "需要 HTTPS、安全存储及支持离线的浏览器。 / Use HTTPS and a browser with offline storage.",
    )
  await navigator.serviceWorker.register("/driver-kit/worker.js", { scope: "/driver-kit/" })
  let timer = 0
  try {
    await Promise.race([
      navigator.serviceWorker.ready,
      new Promise<never>((_, no) => {
        timer = window.setTimeout(
          () => no(Error("未能缓存离线页面，请保持联网重试。 / Reconnect to prepare offline pages.")),
          30000,
        )
      }),
    ])
  } finally {
    clearTimeout(timer)
  }
}
function passcodeLabel(id: string) {
  return id.slice(0, 6).toUpperCase()
}

function Entry({ accept }: { accept: (v: Vault) => void }) {
  const { lang, t } = useLang()
  const [fresh, show] = useState<RecordBook>()
  const [options, set] = useState<Label[]>()
  const [failure, fail] = useState("")
  const [selected, pick] = useState(location.hash.slice(1))
  const [prepareKit, change] = useState(() => location.hash.match(/^#prepare=(\d+)\.(\d+)$/))
  useEffect(() => {
    let active = true
    const init = async () => {
      if (prepareKit) {
        await worker()
        const book = await prepare(Number(prepareKit[1]), Number(prepareKit[2]), lang)
        if (active) show(book)
      } else if (navigator.onLine && "serviceWorker" in navigator) {
        navigator.serviceWorker
          .register("/driver-kit/worker.js", { scope: "/driver-kit/" })
          .catch(() => {})
      }
      const choices = await list()
      if (active) {
        set(choices)
        pick((id) => (choices.some((x) => x.id === id) ? id : choices[0]?.id || ""))
      }
    }
    init().catch((e) => {
      if (active) fail(e.message)
    })
    return () => {
      active = false
    }
  }, [prepareKit, lang])
  function openList() {
    show(undefined)
    set(undefined)
    fail("")
    change(null)
    history.replaceState(null, "", "/driver-kit/")
  }
  const submit = useSubmit(async (data) => {
    const pass = String(data.get("pass") || "")
    if (fresh) {
      if (pass.trim().length < 12)
        throw Error(t("本机口令至少 12 个字符。", "Use at least 12 characters."))
      if (pass !== data.get("repeat")) throw Error(t("两次口令不一致。", "Passphrases do not match."))
      const v = await create(fresh, pass)
      accept(v)
    } else {
      try {
        accept(await unlock(selected, pass))
      } catch {
        throw Error(
          t("无法解锁。请核对本机记录和口令。", "Unable to unlock. Check local record and passphrase."),
        )
      }
    }
  })
  if (failure)
    return (
      <section>
        <p className="negative" role="alert">
          {failure}
        </p>
        {prepareKit && (
          <button className="link" onClick={openList}>
            {t("查看已保存记录", "Open existing records")}
          </button>
        )}
      </section>
    )
  if (!options) return <Load />
  if (!options.length && !fresh)
    return (
      <section className="kit-entry">
        <LockKeyhole size={26} />
        <h1>{t("本机暂无离线记录", "No offline records")}</h1>
        <p>
          {t(
            "联网后由司机在已出发的运次页面准备。",
            "Prepare a kit online from an active trip as its driver.",
          )}
        </p>
      </section>
    )
  return (
    <section className="kit-entry">
      <LockKeyhole size={24} />
      <h1>
        {fresh
          ? t("准备离线作业", "Prepare offline records")
          : t("解锁离线记录", "Unlock local records")}
      </h1>
      {fresh && (
        <>
          <div>
            <strong>
              {fresh.number} · {fresh.plate}
            </strong>
            <p>
              {fresh.company} · {fresh.operator} · {fresh.stops.length} {t("站", "stops")}
            </p>
          </div>
          <p>
            {t(
              "请在获准的个人设备上设置独立口令，勿使用登录密码。口令无法找回。清除浏览器数据或设备存储不足可能丢失未补传记录。",
              "Set a separate passphrase on an approved personal device. Never reuse a sign-in password. Forgotten passphrases cannot be recovered. Clearing browser data or low storage may cause loss of unsent entries.",
            )}
          </p>
          <p>
            {t(
              "本机记录加密保存，页面解锁且联网时自动按序补传。请保留原始凭据直到收到正式回执。",
              "Entries are encrypted locally and sync in order while online and unlocked. Retain originals until acknowledgments arrive.",
            )}
          </p>
        </>
      )}
      <form className="stack" onSubmit={submit.run}>
        {!fresh && (
          <label>
            {t("本机记录", "Local record")}
            <select value={selected} onChange={(e) => pick(e.target.value)}>
              {options.map((o) => (
                <option key={o.id} value={o.id}>
                  {passcodeLabel(o.id)} · {timestamp(new Date(o.created).toISOString())}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          {t("本机口令", "Local passphrase")}
          <input
            name="pass"
            type="password"
            minLength={12}
            maxLength={250}
            autoComplete="off"
            required
          />
        </label>
        {fresh && (
          <label>
            {t("重复本机口令", "Repeat passphrase")}
            <input name="repeat" type="password" autoComplete="off" required />
          </label>
        )}
        {submit.error && (
          <p className="negative" role="alert">
            {submit.error}
          </p>
        )}
        <button className="btn primary" disabled={submit.busy}>
          {fresh ? t("加密保存", "Encrypt and save") : t("解锁", "Unlock")}
        </button>
      </form>
      {fresh && options.length > 0 && (
        <button className="link" onClick={openList}>
          {t("已有本机记录", "View saved records")} · {options.length}
        </button>
      )}
    </section>
  )
}

export default function DriverKit() {
  const [lang, set] = useState<Lang>(() => (localStorage.getItem("pf-lang") === "en" ? "en" : "zh"))
  const [vault, update] = useState<Vault>()
  const [online, connect] = useState(navigator.onLine)
  const t = (zh: string, en: string) => (lang === "zh" ? zh : en)
  const toggle = () => set(lang === "zh" ? "en" : "zh")
  useEffect(() => {
    const network = () => connect(navigator.onLine)
    window.addEventListener("offline", network)
    window.addEventListener("online", network)
    return () => {
      window.removeEventListener("offline", network)
      window.removeEventListener("online", network)
    }
  }, [])
  useEffect(() => {
    document.title = t("司机离线作业", "Driver offline records") + " · Portfold"
    document.documentElement.lang = lang === "en" ? "en" : "zh-CN"
  }, [lang])
  function accept(v: Vault) {
    history.replaceState(null, "", "/driver-kit/#" + v.id)
    update(v)
  }
  function lock(removed = false) {
    if (removed) history.replaceState(null, "", "/driver-kit/")
    update(undefined)
  }
  return (
    <Locale.Provider value={{ t, toggle, lang }}>
      <main className="kit">
        <header>
          <Brand />
          <span>
            {online ? <Wifi size={15} /> : <CloudOff size={15} />}
            {online ? t("联网", "Online") : t("已离线", "Offline")}
          </span>
          <button className="btn" onClick={toggle}>
            {lang === "zh" ? "EN" : "中文"}
          </button>
        </header>
        {vault ? (
          <Journal key={vault.id} initial={vault} lock={lock} online={online} />
        ) : (
          <Entry accept={accept} />
        )}
        <footer>
          {vault && (
            <span>
              {t("本机编号", "Device record")} · {passcodeLabel(vault.id)}
            </span>
          )}
          <a className="link" href="/">
            {t("返回在线工作台", "Online workspace")}
          </a>
        </footer>
      </main>
    </Locale.Provider>
  )
}
