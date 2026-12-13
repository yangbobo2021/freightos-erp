// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { readFileSync } from "node:fs"
import {
  test,
  open,
  button,
  field,
  dialog,
  save,
  colleague,
  peerAccess,
  fit,
  fill,
  lookup,
} from "./support"
import { railway, acceptedOrder, wayJob, plannedTrain, verification, terms, routeOrder } from "./rail"

test("approve a carload 404 and import the matching functional acknowledgement", async ({
  page: p,
  browser,
  add,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const approve = await peerAccess(lead)
    const setup = await railway(add, approve)
    const { id } = setup
    setup.start = await setup.register("C", "USCHI")
    setup.end = await setup.register("D", "USNYC")
    const wagon = await setup.wagon(
      "NA",
      { scheme: "mark", serial: "TSTX" + String(parseInt(id, 16) % 1000000) },
      setup.start,
    )
    const train = await plannedTrain(add, setup, {}, wagon)
    const job = await wayJob(add, setup, {}, { origin: "USCHI", destination: "USNYC" })
    const order = await routeOrder(add, await acceptedOrder(add, setup, job, { service: "full" }), train)
    const path = order.link.slice(1) + "/"
    const preview = (await add(path + "papers", { profile: "na" }, order.version)) as unknown as {
      preview: { options: { values: { codes: { part: unknown }[] } }[] }
    }
    const values = preview.preview.options[0].values
    const note = await add(
      path + "prepare-na",
      {
        ...values,
        ...terms(id),
        routing: "Carrier direct",
        medium: "electronic",
        codes: values.codes.map((c) => ({ ...c, code: "0123456" })),
      },
      order.version,
    )
    await setup.accept(note)
    const profile = await add("work/rail-mailboxes/0/new", {
      carrier: setup.carrier.id,
      profile: "cn8050",
      sender: id,
      qualifier: "ZZ",
      application: "APP",
      separator: "tilde",
      zone: "UTC",
      agreement: "Test contract " + id,
      ...verification,
    })
    await setup.accept(profile)
    await p.goto(profile.link)
    await open(p, "从运单准备 404")
    await lookup(p, "note", note.number)
    await button(dialog(p), "查看方案").click()
    await expect(dialog(p).getByText("0123456").first()).toBeVisible()
    await button(dialog(p), "核对方案").click()
    await fill(dialog(p), {
      interchange: "000000009",
      batch: "91",
      transaction: "0010",
      start_city: "Chicago",
      start_region: "IL",
      start_postal: "60601",
      end_city: "New York",
      end_region: "NY",
      end_postal: "10001",
      contact: "Freight desk",
      phone: "2025550112",
      net_lb: "41000",
      scale: "Weight check",
      email: "rail@example.org",
      pack: "BOX",
      authority: "Authorised test",
      ...verification,
    })
    await field(dialog(p), "release").check()
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await expect(p.getByText("测试 404", { exact: true })).toHaveCount(0)
    await lead.goto(p.url())
    await open(lead, "复核 404 指令", verification)
    await field(dialog(lead), "decision").selectOption("accept")
    await save(lead)
    await expect(lead.locator("h1 .badge")).toHaveText("可交出")
    await p.reload()
    const pending = p.waitForEvent("download")
    await p.getByText("测试 404", { exact: true }).click()
    const text = readFileSync(await (await pending).path(), "ascii")
    expect(text).toContain("~ST*404*0010~")
    expect(text).toContain("~M3*R*")
    expect(text).toContain("*CN*L*B~")
    await open(p, "登记 404 交出", {
      at: new Date().toISOString().slice(0, 23),
      reference: "TR-" + id,
      ...verification,
    })
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待回执")
    const stamp = new Date().toISOString().replace(/[-:T]/g, "")
    const date = stamp.slice(0, 8),
      time = stamp.slice(8, 12)
    const reply = [
      "ISA*00*          *00*          *02*CN             *ZZ*" +
        id.padEnd(15) +
        "*" +
        date.slice(2) +
        "*" +
        time +
        "*^*00805*000000229*0*T*:",
      "GS*FA*CN*APP*" + date + "*" + time + "*20*X*008050",
      "ST*997*0002",
      "AK1*SR*91",
      "AK2*404*0010",
      "AK5*A",
      "AK9*A*1*1*1",
      "SE*6*0002",
      "GE*1*20",
      "IEA*1*000000229",
      "",
    ].join("~")
    await open(p, "核对 997 或 824", {
      received: new Date().toISOString().slice(0, 23),
      ...verification,
    })
    await dialog(p).getByLabel("接收时间 · 时区").selectOption("+00:00")
    await field(dialog(p), "original").setInputFiles({
      name: "accept.edi",
      mimeType: "application/edi-x12",
      buffer: Buffer.from(reply),
    })
    await expect(dialog(p).getByText(/已读取/)).toBeVisible()
    await save(p)
    await expect(p.getByText("格式接受", { exact: true }).first()).toBeVisible()
    await lead.goto(p.url())
    await lead.setViewportSize({ width: 390, height: 850 })
    await open(lead, "复核托运回执", verification)
    await field(dialog(lead), "decision").selectOption("accept")
    await save(lead)
    await expect(lead.locator("h1 .badge")).toHaveText("已核实")
    await fit(lead)
    await lead.goto(note.link)
    const records = lead.getByRole("table", { name: "托运指令" })
    await expect(records).toContainText("格式接受")
    await expect(records).toContainText("待回执")
  } finally {
    await lead.close()
  }
})
