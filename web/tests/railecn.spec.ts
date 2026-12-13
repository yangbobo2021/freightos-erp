// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { existsSync, readFileSync } from "node:fs"
import { test, save, open, field, fit, dialog, colleague, peerAccess } from "./support"
import {
  railway,
  acceptedOrder,
  wayJob,
  plannedTrain,
  verification,
  terms,
  routeOrder,
  handoff,
  afterHours,
} from "./rail"
import { day } from "../src/labels"

test("verify an ECN file then match partner acknowledgement at the conversion station", async ({
  page: p,
  browser,
  add,
}) => {
  test.skip(!existsSync("../.local/rail-ecn/1.4/CIM_SMGS_ECN_1.4.xsd"), "Install ECN 1.4 catalogue")
  const lead = await colleague(browser, add, "manager")
  try {
    const setup = await railway(add, await peerAccess(lead))
    const { id } = setup
    setup.start = await setup.register("E", "DEBER", { code: "100000" })
    const via = await setup.register("V", "DEHAM", { code: "200000" })
    setup.end = await setup.register("F", "PLPOZ", { code: "300000" })
    const wagon = await setup.wagon("EC", { scheme: "evn", serial: "338447961008" }, setup.start)
    const train = await plannedTrain(add, setup, { route: [setup.start, via, setup.end] }, wagon)
    const job = await wayJob(add, setup, {}, { destination: "PLPOZ", direction: "export" })
    const order = await routeOrder(
      add,
      await acceptedOrder(add, setup, job, { service: "full" }, "PK"),
      train,
    )
    const path = order.link.slice(1) + "/"
    const preview = (await add(
      path + "papers",
      { profile: "joint", boundary: via.id },
      order.version,
    )) as unknown as { preview: { options: { values: { codes: { part: unknown }[] } }[] } }
    const values = preview.preview.options[0].values
    const note = await add(
      path + "prepare-joint",
      {
        ...values,
        ...terms(id),
        reference: "112345",
        medium: "electronic",
        codes: values.codes.map((c) => ({ ...c, code: "012345" })),
        transition: "to_smgs",
        participants: "Licensed operators",
        contracted: day(-6),
        clause: "Agreed clause",
        border: "Frontier terminals",
        weight_method: "Scale",
        language: "By agreement",
        provider: "Carrier",
      },
      order.version,
    )
    const verified = await setup.accept(note)
    await add(
      note.link.slice(1) + "/accept",
      handoff(-101, "SIGN" + id, { signature: "Certified", original: "Archive" }),
      verified.version,
    )
    const profile = await add("work/rail-ecn/0/new", {
      note: note.id,
      partner: setup.owner.id,
      agreement: "Exercise",
      usage: "T",
      side: "offer",
      local: "3456",
      remote: "4567",
      own: "1234",
      other: "2345",
      dossier: "1234202501050000001",
      ship_country: "DE",
      delivery_country: "PL",
      ship_city: "Berlin",
      delivery_city: "Poznan",
      origin_uic: 80,
      boundary_uic: 80,
      boundary_rail: "EX",
      destination_rail: "YZ",
      currency: "EUR",
      charged: "20000",
      tariff: "T",
      transit: "EUR",
      prepaid: "EUR",
      collect: "PLN",
      item: 1,
      km: 72,
      conversion: afterHours(9),
      ...verification,
    })
    await setup.accept(profile)
    await p.goto(profile.link)
    await open(p, "生成交接报文", { identifier: "41", reference: "SENT01", ...verification })
    await field(dialog(p), "message").selectOption("ECN")
    await save(p)
    const review = async () => {
      await lead.goto(p.url())
      await open(lead, "复核 ECN 消息", verification)
      await field(dialog(lead), "decision").selectOption("accept")
      await save(lead)
    }
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await review()
    await expect(lead.locator("h1 .badge")).toHaveText("待交出")
    await p.reload()
    const pending = p.waitForEvent("download")
    await p.getByText("ECN 原文", { exact: true }).click()
    const xml = readFileSync(await (await pending).path(), "utf8")
    expect(xml).toContain("<WagonNumber>338447961008</WagonNumber>")
    expect(xml).toContain("<TestIndicator>1</TestIndicator>")
    await open(p, "登记报文交出", {
      ...handoff(0, "TR" + id),
      at: new Date().toISOString().slice(0, 23),
    })
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已交出")
    await p.goto(profile.link)
    await expect(p.locator("h1 .badge")).toHaveText("待接方答复")
    const at = new Date().toISOString().replace("Z", "+00:00")
    const response = xml
      .replace(">ECN<", ">ACK<")
      .replace(">3456<", ">TMP<")
      .replace(">4567<", ">3456<")
      .replace(">TMP<", ">4567<")
      .replace(">1234<", ">TMP<")
      .replace(">2345<", ">1234<")
      .replace(">TMP<", ">2345<")
      .replace("SENT01", "ACK01")
      .replace(/PreparationDatetime>[0-9][^<]+</g, "PreparationDatetime>" + at + "<")
    await open(p, "导入对方报文", { received: new Date().toISOString().slice(0, 23), ...verification })
    await dialog(p).getByLabel("接收时间 · 时区").selectOption("+00:00")
    await field(dialog(p), "original").setInputFiles({
      name: "ack.xml",
      mimeType: "application/xml",
      buffer: Buffer.from(response),
    })
    await expect(dialog(p).getByText(/已读取/)).toBeVisible()
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await lead.setViewportSize({ width: 390, height: 850 })
    await review()
    await expect(lead.locator("h1 .badge")).toHaveText("已核收")
    await fit(lead)
    await lead.goto(note.link)
    await expect(lead.getByRole("table", { name: "电子交接 ECN" })).toContainText("已确认交接")
  } finally {
    await lead.close()
  }
})
