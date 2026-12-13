// SPDX-FileCopyrightText: 2026 yangbobo2021
import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"
import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"
import type { Plugin } from "vite"

const kit: Plugin = {
  name: "driver-kit",
  apply: "build",
  enforce: "post",
  generateBundle(_options, bundle) {
    const script = readFileSync(new URL("./kit-worker.js", import.meta.url), "utf8")
    const shell = Object.keys(bundle)
      .filter((p) => /^assets\/.*\.(?:css|js|svg)$/.test(p))
      .sort()
      .map((p) => "/" + p)
    const source = script.replace("__PAGES__", JSON.stringify(shell))
    const revision = createHash("sha256").update(source).digest("hex").slice(0, 20)
    this.emitFile({
      type: "asset",
      fileName: "driver-kit/worker.js",
      source: source.replace("__BUILD__", revision),
    })
  },
}

export default defineConfig({
  plugins: [react(), kit],
  server: {
    host: "127.0.0.1",
    proxy: { "/api": "http://127.0.0.1:8126" },
  },
})
