// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  link,
  field,
  dialog,
  open,
  fill,
  save,
  fit,
  lookup,
  unique,
  colleague,
} from "./support"
import { day } from "../src/labels"

test("record a broker mandate, acknowledge documents and post clearance with independent evidence", async ({
  page: p,
  add,
  browser,
}) => {
  const tag = unique()
  const buyer = await add("customers", { name: "Blue Glass " + tag })
  const agent = await add("customers", { name: "Broker " + tag, relations: ["broker"] })
  const lane = { origin: "CNSHA", destination: "DEHAM", direction: "export" }
  const vessel = await add("consols", {
    ...lane,
    mbl: "M" + tag,
    vessel: "Bright",
    voyage: tag,
    carrier: "Line " + tag,
    etd: day(1),
    eta: day(13),
  })
  const j = await add("shipments", {
    ...lane,
    customer: buyer.id,
    consol: vessel.id,
    booking: "BK" + tag,
    goods: "Lights",
    quantity: 1,
    equipment: "LCL",
    packages: 12,
    weight: "85",
    ready_on: day(-3),
  })
  const file = async (kind: string) => {
    const doc = await add("documents", { shipment: j.id, kind, text: "Evidence " + kind + " " + tag })
    await add("documents/" + doc.id + "/review", { fields: {}, note: "Crosschecked" }, doc.version)
    return doc
  }
  const invoice = await file("invoice")
  const proof = await file("other")
  const url = "/shipments/" + j.id
  const at = (n: number) => day(-1) + "T" + String(n).padStart(2, "0") + ":00"
  const peer = await colleague(browser, add, "manager")
  try {
    await p.goto(url + "?tab=documents")
    await link(p, "委托报关行").click()
    await open(p, "安排报关")
    await expect(field(dialog(p), "shipment")).toHaveValue(new RegExp(j.number))
    await button(dialog(p), "查看方案").click()
    await button(p.locator(".work-choice").filter({ hasText: "起运地出口" }), "核对方案").click()
    await lookup(p, "broker", agent.number)
    await fill(dialog(p), {
      office: "Shanghai",
      appointed: at(7),
      due: day(),
      authorization: "Mandate " + tag,
    })
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("待交单")
    const instruction = p.url()
    await p.locator('a[href^="/work/dossiers/"]').first().click()
    await open(p, "增加交单项目", { "items-0-name": "Pro forma", evidence: "Signed requirements" })
    await field(dialog(p), "items-0-kind").selectOption("invoice")
    await lookup(p, "items-0-document", invoice.number)
    await save(p)
    await open(p, "提交交单复核", { evidence: "Checked the item and address" })
    await save(p)
    await peer.goto(p.url())
    await open(peer, "复核清单", { evidence: "Compared with mandate" })
    await field(dialog(peer), "decision").selectOption("accept")
    await save(peer)
    await p.reload()
    await open(p, "登记文件交接", { at: at(8), tracking: "Pack" + tag, evidence: "Courier record" })
    await save(p)
    await open(p, "登记逐件回执", { at: at(9), "items-0-receipt": "Broker pack receipt" })
    await field(dialog(p), "items-0-item").selectOption({ label: "Pro forma" })
    await save(p)
    await p.goto(instruction)
    await open(p, "登记受理", {
      at: at(10),
      reference: "Customs" + tag,
      origin: "Broker call",
      evidence: "Declaration accepted",
    })
    await save(p)
    await open(p, "登记放行通知", {
      at: at(11),
      reference: "Release" + tag,
      authority: "Port authority",
      evidence: "Broker record",
    })
    await lookup(p, "original", proof.number)
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("放行待复核")
    await expect(button(p, "独立核实放行")).toHaveCount(0)
    await peer.goto(instruction)
    const docLink = peer.locator('a[href="/documents/' + proof.id + '"]')
    await expect(docLink).toContainText(proof.number)
    await docLink.click()
    await expect(peer.locator("h1")).toBeVisible()
    await peer.goto(instruction)
    await open(peer, "独立核实放行", { evidence: "Authority record matched" })
    await field(dialog(peer), "decision").selectOption("approve")
    await save(peer)
    await p.goto(url)
    for (const step of ["确认订舱", "登记装载"]) {
      await open(p, step, { occurred_on: day(-1), evidence: step })
      await save(p)
    }
    await link(p, "凭回执登记放行").click()
    await open(p, "登记单票放行", { evidence: "Checked against job" })
    await save(p)
    await p.setViewportSize({ width: 375, height: 740 })
    await expect(p.locator(".work-board")).toContainText("登记节点")
    await fit(p)
    await p.goto(url + "?tab=documents")
    await expect(p.locator(".carriage-list")).toContainText("已核实放行")
    await expect(p.locator("h1 .badge")).toHaveText("已放行")
    await fit(p)
  } finally {
    await peer.close()
  }
})
