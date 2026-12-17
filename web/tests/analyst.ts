// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { colleague, test as base } from "./support"

// Keep the normal per-person assistant quota independent for each conversation.
export const test = base.extend<{ analyst: Page }>({
  analyst: async ({ browser, add }, use) => {
    const p = await colleague(browser, add, "manager")
    const errors: string[] = []
    p.on("pageerror", (e) => errors.push(e.message))
    p.on("response", (r) => {
      if (r.status() === 429 || r.status() >= 500) errors.push(r.url() + " " + r.status())
    })
    try {
      await use(p)
      expect(errors).toEqual([])
    } finally {
      await p.close()
    }
  },
})
