// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useRef, useState, useEffect, type PointerEvent } from "react"
import { Camera, Eraser, PenLine } from "lucide-react"
import { useLang } from "../api"
import "./proof.css"

type Props = { name: string; value: string; title: string; set: (v: string) => void }
export function SignatureInput({ value, title, name, set }: Props) {
  const { t } = useLang()
  const canvas = useRef<HTMLCanvasElement>(null)
  const current = useRef<{ id: number; point: [number, number]; drawn: boolean } | null>(null)
  const last = useRef("")
  const [notice, say] = useState("")
  const [active, draw] = useState(false)
  useEffect(() => {
    const element = canvas.current
    if (!element || last.current === value) return
    last.current = value
    const ctx = element.getContext("2d")!
    ctx.clearRect(0, 0, element.width, element.height)
    if (value.startsWith("data:image/png;base64,")) {
      const img = new Image()
      img.onload = () => {
        if (last.current === value && !current.current) ctx.drawImage(img, 0, 0)
      }
      img.src = value
    }
  }, [value])
  function locate(e: PointerEvent<HTMLCanvasElement>): [number, number] {
    const el = e.currentTarget
    const box = el.getBoundingClientRect()
    return [
      ((e.clientX - box.left) * el.width) / box.width,
      ((e.clientY - box.top) * el.height) / box.height,
    ]
  }
  function down(e: PointerEvent<HTMLCanvasElement>) {
    if (current.current || e.button !== 0) return
    e.preventDefault()
    e.currentTarget.setPointerCapture(e.pointerId)
    current.current = { id: e.pointerId, point: locate(e), drawn: false }
    draw(true)
    say("")
  }
  function move(e: PointerEvent<HTMLCanvasElement>) {
    const stroke = current.current
    if (!stroke || e.pointerId !== stroke.id) return
    const ctx = e.currentTarget.getContext("2d")!
    ctx.lineWidth = 5
    ctx.lineCap = "round"
    ctx.strokeStyle = "#132e42"
    const next = locate(e)
    if (Math.hypot(next[0] - stroke.point[0], next[1] - stroke.point[1]) < 0.5) return
    ctx.beginPath()
    ctx.moveTo(...stroke.point)
    ctx.lineTo(...next)
    ctx.stroke()
    stroke.point = next
    stroke.drawn = true
  }
  function finish(e: PointerEvent<HTMLCanvasElement>) {
    const stroke = current.current
    if (!stroke || e.pointerId !== stroke.id) return
    current.current = null
    draw(false)
    if (stroke.drawn) {
      const data = e.currentTarget.toDataURL("image/png")
      last.current = data
      set(data)
    } else if (!value) say(t("请在签名区书写。", "Please sign inside the area."))
  }
  function clear() {
    current.current = null
    draw(false)
    const el = canvas.current!
    el.getContext("2d")!.clearRect(0, 0, el.width, el.height)
    last.current = ""
    set("")
    say("")
  }
  return (
    <div className="proof-input">
      <input type="hidden" name={name} value={value} />
      <div className="proof-pad">
        {!value && !active && (
          <span>
            <PenLine size={19} />
            {t("请在此签名", "Sign here")}
          </span>
        )}
        <canvas
          width={880}
          height={280}
          ref={canvas}
          aria-label={title}
          onPointerDown={down}
          onPointerMove={move}
          onPointerUp={finish}
          onPointerCancel={finish}
          onLostPointerCapture={finish}
        />
      </div>
      <footer>
        <small role="status">{notice || (value ? t("已签写", "Signature captured") : "")}</small>
        <button type="button" className="btn tiny" onClick={clear}>
          <Eraser size={14} />
          {t("清空签名", "Clear signature")}
        </button>
      </footer>
    </div>
  )
}

export function PhotoInput({ value, title, name, set }: Props) {
  const { t } = useLang()
  const [error, fail] = useState("")
  const [busy, pending] = useState(false)
  const token = useRef(0)
  async function read(file: File) {
    const id = ++token.current
    set("")
    fail("")
    pending(true)
    try {
      if (file.size > 16000000 || !["image/jpeg", "image/png", "image/webp"].includes(file.type))
        throw new Error()
      const img = await createImageBitmap(file, { imageOrientation: "from-image" })
      try {
        if (token.current !== id) return
        const scale = Math.min(1, 1920 / Math.max(img.width, img.height))
        const canvas = document.createElement("canvas")
        canvas.width = Math.max(1, Math.round(img.width * scale))
        canvas.height = Math.max(1, Math.round(img.height * scale))
        const ctx = canvas.getContext("2d")!
        ctx.fillStyle = "#ffffff"
        ctx.fillRect(0, 0, canvas.width, canvas.height)
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height)
        const src = canvas.toDataURL("image/jpeg", 0.87)
        if (src.length > 5500000 || !src.startsWith("data:image/jpeg;base64,")) throw new Error()
        set(src)
      } finally {
        img.close()
      }
    } catch {
      if (token.current === id)
        fail(
          t(
            "无法读取，请换用 16 MB 以内的 JPEG、PNG 或 WebP 文件。",
            "Choose a readable JPEG, PNG or WebP under 16 MB.",
          ),
        )
    } finally {
      if (token.current === id) pending(false)
    }
  }
  return (
    <div className="proof-input">
      <div className="proof-attach">
        <Camera size={18} />
        <input
          type="file"
          accept="image/jpeg,image/png,image/webp"
          name={name}
          aria-label={title}
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ""
            if (file) void read(file)
          }}
        />
      </div>
      {busy && (
        <input
          required
          readOnly={false}
          value=""
          onChange={() => {}}
          aria-label={t("正在处理影像", "Preparing image")}
          placeholder={t("正在处理影像…", "Preparing image…")}
        />
      )}
      {error && <small role="alert">{error}</small>}
      {value && (
        <>
          <img src={value} alt={title} />
          <footer>
            <small>{t("已准备上传", "Ready to upload")}</small>
            <button className="btn tiny" type="button" onClick={() => set("")}>
              {t("移除照片", "Remove photo")}
            </button>
          </footer>
        </>
      )}
    </div>
  )
}
