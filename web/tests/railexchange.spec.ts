// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { readFileSync } from "node:fs"
import { test, open, field, dialog, save, colleague, peerAccess, fit, lookup } from "./support"
import { day } from "../src/labels"
import { railway, acceptedOrder, wayJob, plannedTrain, verification, terms, routeOrder } from "./rail"

test("compare returned interline XML, review it on mobile and record acceptance", async ({
  page: p,
  browser,
  add,
}) => {
  const lead = await colleague(browser, add, "manager")
  try {
    const approve = await peerAccess(lead)
    const setup = await railway(add, approve)
    const { id } = setup
    const train = await plannedTrain(add, setup)
    const order = await routeOrder(add, await acceptedOrder(add, setup, await wayJob(add, setup)), train)
    const path = order.link.slice(1) + "/"
    const preview = (await add(path + "papers", { profile: "cim" }, order.version)) as unknown as {
      preview: { options: { values: object }[] }
    }
    const r = await add(
      path + "prepare-cim",
      {
        ...preview.preview.options[0].values,
        ...terms(id),
        clause: "Partner agreement",
        medium: "electronic",
      },
      order.version,
    )
    await setup.accept(r)
    await p.goto(r.link)
    await open(p, "准备国际联运交接", {
      agreement: "Agreed XML",
      mandate: "Signed",
      issuer_code: "AB12",
      contracted: day(-6),
      "services-0-code": "X01",
      "services-0-abbreviation": "EX",
      "services-0-payer": "P1",
      ...verification,
    })
    await field(dialog(p), "channel").selectOption("partner")
    await lookup(p, "partner", "Rail " + id)
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待复核")
    await lead.goto(p.url())
    await open(lead, "复核电子交接", verification)
    await field(dialog(lead), "decision").selectOption("accept")
    await save(lead)
    await expect(lead.locator("h1 .badge")).toHaveText("待交出")
    await p.reload()
    const pending = p.waitForEvent("download")
    await p.getByText("回件结构样本", { exact: true }).click()
    const template = readFileSync(await (await pending).path(), "utf8")
    expect(template).toContain("<ConsignmentNumber>RN-" + id)
    const data = template.replace(
      /<pf:Reference(?:\s*\/>|><\/pf:Reference>)/,
      "<pf:Reference>R-" + id + "</pf:Reference>",
    )
    await open(p, "登记外部交接", {
      at: new Date().toISOString().slice(0, 23),
      counterparty: "Carrier",
      reference: "TR-" + id,
      ...verification,
    })
    await dialog(p).getByLabel("实际时间 · 时区").selectOption("+00:00")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待回件")
    const signed = new Date().toISOString().slice(0, 23)
    await open(p, "核对联运 XML", {
      received: new Date().toISOString().slice(0, 23),
      reference: "R-" + id,
      signature: "Checked outside",
      custody: "Carrier file",
      counterparty: "Rail " + id,
      ...verification,
    })
    await dialog(p).getByLabel("收到签认材料时间 · 时区").selectOption("+00:00")
    await field(dialog(p), "input").setInputFiles({
      name: "advice.xml",
      mimeType: "application/xml",
      buffer: Buffer.from(data),
    })
    await expect(dialog(p).getByText(/已读取/)).toBeVisible()
    await save(p)
    await expect(p.getByText(/未发现所比字段差异/)).toBeVisible()
    await lead.goto(p.url())
    await lead.setViewportSize({ width: 390, height: 850 })
    await open(lead, "复核回件", verification)
    await field(dialog(lead), "decision").selectOption("accept")
    await save(lead)
    await expect(lead.locator("h1 .badge")).toHaveText("待签认")
    await fit(lead)
    await p.reload()
    await open(p, "凭回件登记签认", { at: signed, ...verification })
    await dialog(p).getByLabel("承运方实际签认时间 · 时区").selectOption("+00:00")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已签认")
    await expect(p.getByRole("table", { name: "电子交接" })).toContainText("TR-" + id)
  } finally {
    await lead.close()
  }
})
