// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect } from "react"
export function useFresh(retry: () => void, paused = false) {
  useEffect(() => {
    if (paused) return
    function refresh() {
      if (!document.hidden) retry()
    }
    const timer = window.setInterval(refresh, 60000)
    document.addEventListener("visibilitychange", refresh)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", refresh)
    }
  }, [retry, paused])
}
