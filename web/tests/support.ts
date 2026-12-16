// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, test as base, type Page, type Locator, type Browser } from "@playwright/test"
import { execFileSync } from "node:child_process"
import { randomBytes } from "node:crypto"

export async function printedPage(page: Page) {
  // An earlier screen override also affects Chrome's PDF renderer.
  await page.emulateMedia({ media: null })
  // Pass the actual PDF by path. A synchronous pipe of a large multilingual
  // document can block the runner before its normal test timeout can fire.
  const path = base.info().outputPath("print-" + unique() + ".pdf")
  await page.pdf({ format: "A4", printBackground: true, path })
  return execFileSync(
    "../.venv/bin/python",
    [
      "-c",
      "import sys, pypdf; print(' '.join(p.extract_text() for p in pypdf.PdfReader(sys.argv[1]).pages))",
      path,
    ],
    { encoding: "utf-8", timeout: 20000 },
  ).replace(/\s+/g, " ")
}

const company = "澜桥物流验收"
export const fixtureProvider =
  process.env.PORTFOLD_BROWSER_PROVIDER === "bigmodel" ? "bigmodel" : "openai"
export const fixtureModel = fixtureProvider === "bigmodel" ? "glm-5.3-flash" : "offline-browser-fixture"
export const button = (p: Page | Locator, name: string) => p.getByRole("button", { name, exact: true })
export const link = (p: Page | Locator, name: string) => p.getByRole("link", { name, exact: true })
export const field = (p: Page | Locator, key: string) => p.locator('[name="' + key + '"]')
export const dialog = (p: Page) => p.getByRole("dialog").last()
export const unique = () => randomBytes(4).toString("hex").toUpperCase()
export const fill = async (p: Page | Locator, values: Record<string, string>) => {
  for (const [key, v] of Object.entries(values)) await field(p, key).fill(v)
}
export const save = async (p: Page, name = "确认") => {
  await button(dialog(p), name).click()
  try {
    await expect(p.locator("dialog[open]")).toHaveCount(0)
  } catch (error) {
    const alerts = await dialog(p).getByRole("alert").allTextContents()
    if (alerts.length) throw new Error(name + " · " + alerts.join(" / ").slice(0, 320), { cause: error })
    throw error
  }
}
export const open = async (p: Page, name: string, values: Record<string, string> = {}) => {
  await button(p, name).click()
  await expect(dialog(p).locator("form")).toBeVisible()
  await fill(dialog(p), values)
}
export const lookup = async (p: Page, key: string, query: string) => {
  await field(dialog(p), key).fill(query)
  await dialog(p).getByRole("option").filter({ hasText: query }).first().click()
}
export const fit = async (p: Page) => {
  await expect
    .poll(() => p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
    .toBeLessThanOrEqual(1)
}

type Session = { setup: boolean; csrf: string; workspaces: { id: number; name: string }[] }
type Reply = { token?: string; id: number; number: string; version: number; link: string; code?: string }
export type Add = (url: string, data: object, version?: number) => Promise<Reply>
async function prepare(p: Page): Promise<Add> {
  const profile: Session = await (await p.request.get("/api/session/")).json()
  const login = await p.request.post("/api/session/", {
    headers: { "X-CSRFToken": profile.csrf },
    data: {
      username: "lin.test",
      password: process.env.PORTFOLD_TEST_RUN_PASSWORD,
      ...(profile.setup ? { company, name: "林远", action: "setup" } : { action: "login" }),
    },
  })
  expect(login.ok()).toBeTruthy()
  return sessionAccess(p, await login.json())
}

export async function peerAccess(page: Page, officeId?: number): Promise<Add> {
  return sessionAccess(page, await (await page.request.get("/api/session/")).json(), officeId)
}

function sessionAccess(p: Page, session: Session, officeId?: number): Add {
  const ws = session.workspaces.find((w) => (officeId ? w.id === officeId : w.name === company))!
  return async (url, data, version) => {
    const r = await p.request.post("/api/" + url + "/", {
      headers: {
        "X-CSRFToken": session.csrf,
        "X-Workspace": String(ws.id),
        ...(version ? { "If-Match": String(version) } : {}),
      },
      data,
    })
    expect(r.ok(), url + " · " + (await r.text()).slice(0, 240)).toBeTruthy()
    return r.json()
  }
}

export const test = base.extend<{ add: Add }>({
  add: async ({ page }, use) => {
    const errors: string[] = []
    page.on("pageerror", (e) => errors.push(e.message))
    page.on("response", (r) => {
      if (r.status() >= 500) errors.push(r.url() + " " + r.status())
    })
    const add = await prepare(page)
    await use(add)
    expect(errors).toEqual([])
  },
})
export async function colleague(browser: Browser, add: Add, role: string) {
  const { token } = await add("team", { action: "invite", role })
  const peer = await browser.newPage()
  const profile: Session = await (await peer.request.get("/api/session/")).json()
  const result = await peer.request.post("/api/session/", {
    headers: { "X-CSRFToken": profile.csrf },
    data: {
      action: "join",
      token,
      username: "peer." + unique().toLowerCase(),
      name: "Reviewer · " + role,
      password: randomBytes(24).toString("hex"),
    },
  })
  expect(result.ok()).toBeTruthy()
  return peer
}

export async function currentRecord(p: Page, url: string, officeId?: number) {
  const session: Session = await (await p.request.get("/api/session/")).json()
  const space = session.workspaces.find((w) => (officeId ? w.id === officeId : w.name === company))!
  const [route, search] = url.split("?")
  const response = await p.request.get("/api" + route + "/" + (search ? "?" + search : ""), {
    headers: { "X-Workspace": String(space.id) },
  })
  expect(response.ok(), url).toBeTruthy()
  return response.json()
}
