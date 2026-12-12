// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState } from "react"
import { ScanBarcode, X } from "lucide-react"
import { useLang } from "../api"

type Detector = new () => { detect: (frame: HTMLVideoElement) => Promise<{ rawValue: string }[]> }

function advance(field: HTMLInputElement) {
  if (!field.form || !field.reportValidity()) return
  const inputs = Array.from(
    field.form.querySelectorAll<HTMLElement>(
      "input:enabled:not([type=hidden]), select:enabled, textarea:enabled",
    ),
  )
  const next = inputs[inputs.indexOf(field) + 1]
  next?.focus()
}

function Camera({ receive, stop }: { receive: (v: string) => void; stop: (failed?: boolean) => void }) {
  const camera = useRef<HTMLVideoElement>(null)
  const callback = useRef({ receive, stop })
  const { t } = useLang()
  useEffect(() => {
    callback.current = { receive, stop }
  })
  useEffect(() => {
    let closed = false
    let live: MediaStream | undefined
    let timer: number | undefined
    const video = camera.current!
    const halt = () => {
      live?.getTracks().forEach((track) => track.stop())
      video.srcObject = null
    }
    const cancel = () => callback.current.stop()
    const hide = () => {
      if (document.hidden) cancel()
    }
    const observe = async () => {
      try {
        const Reader = (window as Window & { BarcodeDetector?: Detector }).BarcodeDetector!
        const reader = new Reader()
        live = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: { facingMode: { ideal: "environment" } },
        })
        if (closed) {
          halt()
          return
        }
        video.srcObject = live
        await video.play()
        async function read() {
          if (closed) return
          try {
            const codes = await reader.detect(video)
            if (closed) return
            if (codes.length === 1 && codes[0].rawValue) {
              callback.current.receive(codes[0].rawValue)
              return
            }
            timer = window.setTimeout(read, 180)
          } catch {
            if (!closed) callback.current.stop(true)
          }
        }
        await read()
      } catch {
        if (!closed) callback.current.stop(true)
      }
    }
    document.addEventListener("visibilitychange", hide)
    window.addEventListener("pagehide", cancel)
    const limit = window.setTimeout(cancel, 45000)
    void observe()
    return () => {
      closed = true
      window.clearTimeout(limit)
      window.clearTimeout(timer)
      document.removeEventListener("visibilitychange", hide)
      window.removeEventListener("pagehide", cancel)
      halt()
    }
  }, [])
  return (
    <div className="scan-feed">
      <video ref={camera} aria-label={t("取景预览", "Scan preview")} playsInline muted />
      <small>
        {t(
          "请只对准一个条码。视频仅在此设备识别。",
          "Point at a single barcode. Video stays on this device.",
        )}
      </small>
    </div>
  )
}

export function ScanInput({
  name,
  title,
  value,
  required,
  limit,
  update,
}: {
  name: string
  title: string
  value: string
  required: boolean
  limit?: number
  update: (v: string) => void
}) {
  const { t } = useLang()
  const [open, show] = useState(false)
  const [error, fail] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const canRead =
    typeof (window as Window & { BarcodeDetector?: Detector }).BarcodeDetector === "function" &&
    !!navigator.mediaDevices?.getUserMedia
  function stop(failed = false) {
    show(false)
    fail(failed)
  }
  return (
    <div>
      <div className={canRead ? "work-refbox" : ""}>
        <input
          ref={input}
          name={name}
          aria-label={title}
          required={required}
          value={value}
          autoCapitalize="off"
          autoComplete="off"
          spellCheck="false"
          enterKeyHint="next"
          placeholder={t("扫码或手动输入", "Scan or enter value")}
          onFocus={() => stop()}
          onChange={(e) => {
            update(e.target.value)
            stop()
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing) {
              e.preventDefault()
              advance(e.currentTarget)
            }
          }}
        />
        {canRead && (
          <button
            type="button"
            className="icon"
            aria-pressed={open}
            aria-label={t("相机扫码", "Camera scan") + " · " + title}
            onBlur={() => stop()}
            onClick={(e) => {
              e.currentTarget.focus()
              fail(false)
              show(!open)
            }}
          >
            {open ? <X size={18} /> : <ScanBarcode size={18} />}
          </button>
        )}
      </div>
      {open && (
        <Camera
          stop={stop}
          receive={(raw) => {
            stop()
            if (/[\r\n]/.test(raw) || (limit && raw.length > limit)) {
              fail(true)
              return
            }
            update(raw)
            requestAnimationFrame(() => {
              if (input.current) advance(input.current)
            })
          }}
        />
      )}
      {error && (
        <small role="alert">
          {t(
            "相机无法读取，请使用扫描枪或手动输入。",
            "Cannot read. Use a handheld scanner or type the value.",
          )}
        </small>
      )}
      {limit && value.length > limit ? (
        <small role="alert">{t("超出可用长度，请重新扫描。", "Value too long. Scan again.")}</small>
      ) : null}
    </div>
  )
}
