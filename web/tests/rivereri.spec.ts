// SPDX-FileCopyrightText: 2026 yangbobo2021
import { createHash } from "node:crypto"
import { existsSync, readFileSync } from "node:fs"
import { expect } from "@playwright/test"
import {
  test,
  save,
  open,
  button,
  field,
  fill,
  dialog,
  fit,
  colleague,
  peerAccess,
  currentRecord,
} from "./support"
import { loadedBarge, evidence, containerId } from "./river"

test("prepare ERINOT from a live allocation and verify the checked file before external handoff", async ({
  page: p,
  browser,
  add,
}) => {
  test.skip(!existsSync("../.local/eri/1.4/erinot.xsd"), "Install the pinned CESNI catalogue")
  const peer = await colleague(browser, add, "manager")
  try {
    const { s, run } = await loadedBarge(p, add, await peerAccess(peer), "02345678")
    await p.goto(run.link)
    await open(p, "准备 ERI 申报", { sender: "CARRIER", receiver: "OFFICE" })
    await field(dialog(p), "message").selectOption("erinot")
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p).getByRole("table", { name: "本段配载" })).toContainText(containerId(s.id))
    await button(dialog(p), "核对方案").click()
    await expect(field(dialog(p), "boxes-0-box")).toHaveValue(containerId(s.id))
    await expect(field(dialog(p), "vessels-0-serial")).toHaveValue("02345678")
    const dims = { length: "9200", width: "950", draught: "280", tonnage: "1250" }
    await fill(dialog(p), {
      name: "Carrier",
      means: "8010",
      scenario: "E2E",
      ...dims,
      "vessels-0-kind": "8010",
      ...Object.fromEntries(Object.entries(dims).map(([k, v]) => ["vessels-0-" + k, v])),
      "boxes-0-iso": "42G1",
      "boxes-0-slot": "0020101",
      ...evidence,
    })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待核对")
    const path = new URL(p.url()).pathname
    await peer.goto(path)
    await open(peer, "复核 ERI 报文", evidence)
    await field(dialog(peer), "decision").selectOption("accept")
    await save(peer)
    await expect(peer.locator("h1 .badge")).toHaveText("待外部交付")
    await p.reload()
    const wait = p.waitForEvent("download")
    await p.getByText("报文原文 XML", { exact: true }).click()
    const body = readFileSync(await (await wait).path())
    expect(body.toString()).toContain(
      "<ContainerIdentificationCode>" + containerId(s.id) + "</ContainerIdentificationCode>",
    )
    expect(body.toString()).toContain("<TestIndicator>1</TestIndicator>")
    const checksum = createHash("sha256").update(body).digest("hex")
    const doc = await currentRecord(p, path)
    expect(doc.content.extra.checksum).toBe(checksum)
    await add(
      path.slice(1) + "/handoff",
      { checksum, at: new Date().toISOString(), reference: "PORT-" + s.id, ...evidence },
      doc.version,
    )
    await p.setViewportSize({ width: 390, height: 844 })
    await p.reload()
    await expect(p.locator("h1 .badge")).toHaveText("待外部回执")
    await fit(p)
    await open(p, "核对 ERIRSP 回执")
    await expect(field(dialog(p), "response")).toHaveCount(1)
  } finally {
    await peer.close()
  }
})
