// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, test, type Page } from "@playwright/test"
import { spawn } from "node:child_process"
import { createHash, randomBytes } from "node:crypto"
import { once } from "node:events"
import { readFile } from "node:fs/promises"
import { createInterface } from "node:readline"
import { button, dialog, field, fill, open, save } from "./support"

const company = "观澜空运试单"
const client = "青溪进出口"
const sender = "sales@example.org"
const original = Buffer.from(
  [
    "From: " + sender,
    "Subject: Air import FRA to PVG",
    "MIME-Version: 1.0",
    "Content-Type: text/plain; charset=utf-8",
    "",
    "Please quote FRA to PVG by air.",
    "Packages: 19",
    "Gross Weight: 184 KG",
    "Volume: 1.8 CBM",
    "",
  ].join("\r\n"),
)

async function inspect(page: Page) {
  const download = page.waitForEvent("download")
  await button(page.locator(".heading"), "下载原件").click()
  expect(await readFile(await (await download).path())).toEqual(original)
  await expect(field(page, "packages")).toHaveValue("19")
}

test("switch a paused office to a verified copy and resume its original air enquiry", async ({
  page: p,
}) => {
  test.setTimeout(20 * 60 * 1000)
  const drill = spawn(".venv/bin/python", ["-m", "scripts.browser_cutover"], {
    cwd: "..",
    stdio: ["pipe", "pipe", "inherit"],
  })
  const closed = once(drill, "close")
  const reader = createInterface({ input: drill.stdout })[Symbol.asyncIterator]()
  async function step(input?: string) {
    if (input) drill.stdin.write(input + "\n")
    const line = await reader.next()
    if (line.done) throw Error("Cutover stopped. See the drill output.")
    return JSON.parse(line.value)
  }
  try {
    const credentials = { username: "office.manager", password: randomBytes(24).toString("hex") }
    const { origin } = await step()
    await p.goto(origin.url)
    await expect(p.locator(".sandbox-bar")).toContainText("隔离试用")
    await expect(p.locator(".sandbox-bar b")).toHaveText(origin.name)
    await fill(p, { company, name: "秦澜", ...credentials })
    await field(p, "training").uncheck()
    await button(p, "创建并进入").click()
    await expect(p.locator(".workspace-button")).toHaveText(company)
    await p.goto(origin.url + "/inbox")
    await button(p, "导入委托").click()
    await button(p, "导入 .eml").click()
    await field(dialog(p), "file").setInputFiles({
      name: "incoming.eml",
      mimeType: "message/rfc822",
      buffer: original,
    })
    await save(p, "保存")
    await inspect(p)
    const enquiry = new URL(p.url()).pathname
    const moved = await step("move")
    expect(moved).toMatchObject({
      source: "sealed",
      pause: "paused",
      state: "paused",
      sessions: 0,
      original: createHash("sha256").update(original).digest("hex"),
      nextCopy: null,
      // One live EML and its independently retained revision must survive cutover.
      exercise: { name: moved.archive, files: 2, counts_for_schedule: true },
      retention: {
        eligible: [],
        blocked: [],
        last_exercise: moved.archive,
        latest: moved.archive,
        copies: [{ name: moved.archive, keep: ["minimum", "held", "within_window", "last_exercise"] }],
      },
    })
    const { restored } = moved
    expect(restored.name).not.toBe(origin.name)
    expect(restored.url).not.toBe(origin.url)
    const stopped = async (base: string) => {
      const response = await p.request.get(base + "/api/session/")
      expect(response.status()).toBe(503)
      expect(response.headers()["cache-control"]).toContain("no-store")
    }
    await stopped(origin.url)
    await stopped(restored.url)
    expect((await step("resume")).state).toBe("active")
    await p.goto(restored.url)
    await expect(p.locator(".sandbox-bar b")).toHaveText(restored.name)
    await expect(field(p, "company")).toHaveCount(0)
    await fill(p, credentials)
    await button(p, "登录").click()
    await expect(p.locator(".workspace-button")).toHaveText(company)
    await p.goto(restored.url + enquiry)
    await inspect(p)
    await p.goto(restored.url + "/customers")
    await open(p, "新建客户", { name: client, email: sender })
    await save(p, "保存")
    await expect(p.locator("h1")).toContainText(client)
    await p.goto(restored.url + enquiry)
    await p.locator(".suggestions button").filter({ hasText: client }).click()
    await button(p, "确认复核").click()
    await expect(button(p, "创建报价")).toBeEnabled()
    await p.reload()
    await expect(button(p, "客户")).toContainText(client)
    await open(p, "创建报价")
    const quote = dialog(p)
    await expect(field(quote, "origin")).toHaveValue("DEFRA")
    await expect(field(quote, "destination")).toHaveValue("CNPVG")
    await expect(field(quote, "mode")).toHaveValue("air")
    await expect(field(quote, "weight")).toHaveValue(/^184(?:\.0+)?$/)
    await expect(field(quote, "volume")).toHaveValue(/^1\.80*$/)
    await field(quote, "direction").selectOption("import")
    await field(quote, "equipment").selectOption("LOOSE")
    await field(quote, "currency").selectOption("USD")
    await field(quote, "basis").selectOption("chargeable")
    await fill(quote, {
      carrier: "Sailwing Air",
      goods: "Linen",
      quantity: "1",
      buy: "2.10",
      sell: "3.20",
    })
    await expect(quote.locator(".price-totals")).toContainText("630.00")
    await expect(quote.locator(".price-totals")).toContainText("960.00")
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待审批")
    await stopped(origin.url)
    expect(await step("finish")).toEqual({ source: "sealed", clients: 0 })
  } finally {
    drill.stdin.end()
    const [code] = await closed
    expect(code).toBe(0)
  }
})
