// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState } from "react"
import { Camera, Mic, Square } from "lucide-react"
import { useLang, useApp } from "../api"
import { writers } from "../labels"
import { useDesk } from "./view"

type Recognition = {
  lang: string
  continuous: boolean
  interimResults: boolean
  start: () => void
  stop: () => void
  abort: () => void
  onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void
  onerror: () => void
  onend: () => void
}
type InputWindow = Window & {
  SpeechRecognition?: new () => Recognition
  webkitSpeechRecognition?: new () => Recognition
}

export function Capture({ onText, disabled }: { onText: (s: string) => void; disabled: boolean }) {
  const { t, lang } = useLang(),
    { workspace, open } = useApp()
  const [listening, set] = useState(false)
  const [permission, prompt] = useState(false)
  const [error, issue] = useState("")
  const current = useRef<Recognition | null>(null)
  const { view } = useDesk()
  const record = view.selected?.length === 1 ? view.selected[0] : undefined
  const speech = window as InputWindow
  const Recognition = speech.SpeechRecognition || speech.webkitSpeechRecognition
  useEffect(
    () => () => {
      const prior = current.current
      current.current = null
      prior?.abort()
    },
    [],
  )
  function start() {
    if (!Recognition) return
    const listen = new Recognition()
    listen.lang = lang === "zh" ? "zh-CN" : "en-US"
    listen.continuous = false
    listen.interimResults = false
    current.current = listen
    listen.onresult = (e) => {
      if (current.current === listen)
        onText(
          Array.from(e.results)
            .map((r) => r[0]?.transcript || "")
            .join(" "),
        )
    }
    listen.onend = () => {
      if (current.current === listen) {
        current.current = null
        set(false)
      }
    }
    listen.onerror = () => {
      if (current.current === listen) {
        issue(
          t(
            "无法使用语音。可检查设备权限或继续打字。",
            "Voice unavailable. Check device permissions or type instead.",
          ),
        )
        set(false)
      }
    }
    prompt(false)
    try {
      set(true)
      listen.start()
    } catch {
      listen.onerror()
    }
  }
  const msg = listening ? t("停止语音", "Stop listening") : t("语音输入", "Voice input")
  return (
    <>
      <button
        className="icon"
        disabled={disabled}
        type="button"
        aria-label={msg}
        title={msg}
        onClick={() => {
          issue("")
          if (listening) current.current?.stop()
          else if (!Recognition)
            issue(
              t(
                "此浏览器未提供语音输入，可使用键盘听写。",
                "This browser does not offer speech input. Use keyboard dictation.",
              ),
            )
          else prompt(!permission)
        }}
      >
        {listening ? <Square size={15} /> : <Mic size={15} />}
      </button>
      {writers.documents.includes(workspace.role) && (
        <button
          className="icon"
          disabled={disabled || listening}
          type="button"
          aria-label={t("拍照采集单证", "Photograph a document")}
          title={t("拍照采集单证", "Photograph a document")}
          onClick={() =>
            open({
              kind: "documents",
              camera: true,
              initial: record?.kind === "shipments" ? { shipment: record.id } : undefined,
            })
          }
        >
          <Camera size={15} />
        </button>
      )}
      {(permission || error) && (
        <div className="pf-speech" role="status">
          {error ||
            t(
              "设备的语音服务可能会上传音频。识别结果只填入输入框，请先核对。",
              "Device speech services may transmit audio. Check the transcript before sending.",
            )}
          {permission && (
            <button type="button" className="btn tiny" onClick={start}>
              {t("开始听写", "Start dictation")}
            </button>
          )}
          <button
            type="button"
            className="plain link"
            onClick={() => {
              prompt(false)
              issue("")
            }}
          >
            {t("继续打字", "Keep typing")}
          </button>
        </div>
      )}
    </>
  )
}
