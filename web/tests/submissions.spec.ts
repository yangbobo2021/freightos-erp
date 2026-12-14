// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, save, fill, field, button, lookup, dialog, fit, link } from "./support"
import { day } from "../src/labels"
import { house, portal } from "./client"

test("ask for papers and return the first version before recording a new original", async ({
  page: p,
  browser,
  add,
}) => {
  const { customer, job, identity } = await house(add)
  const guest = await portal(browser, add, customer.id, ["track", "documents"], [job.id])
  try {
    await p.goto("/work/client-papers")
    await open(p, "请求客户补件", { due: day(2), message: "Confirm your packing list" })
    await lookup(p, "shipment", job.number)
    await lookup(p, "access", "Sea State " + identity)
    await field(dialog(p), "kind").selectOption("packing")
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("等客户交件")
    await button(p, "查看下一步").click()
    await expect(dialog(p).locator(".answer-basis")).toContainText("等客户交件")
    await expect(dialog(p)).not.toContainText("Confirm your packing list")
    await guest.setViewportSize({ width: 360, height: 760 })
    await link(guest, job.number).click()
    await link(guest, "本票补件").click()
    await guest.locator(".cm-entry").click()
    await expect(guest.locator("main")).toContainText("Confirm your packing list")
    await fit(guest)
    const send = async (n: number) => {
      await open(guest, "提交文件")
      await field(dialog(guest), "file").setInputFiles({
        name: "packing-" + n + ".txt",
        mimeType: "text/plain",
        buffer: Buffer.from("Packages: " + n + "\nWeight: 220"),
      })
      await fill(dialog(guest), { note: "For job " + identity })
      await save(guest, "提交文件")
      await expect(guest.locator(".cm-result")).toHaveText("货代核收中")
      await fit(guest)
      if (n === 119) {
        await button(dialog(p), "再查一次").click()
        const next = dialog(p).locator(".answer-basis").last()
        await expect(next).toContainText("跟进依据已变化")
        await expect(next).toContainText("V1")
        await expect(next).not.toContainText("packing-119.txt")
        await link(next, "核对本次交件").click()
      } else {
        await p.reload()
      }
      await expect(p.locator("h1 .badge")).toHaveText("待核收")
      await expect(p.locator(".work-board")).toContainText("packing-" + n + ".txt")
    }
    await send(119)
    await open(p, "核收客户文件", { message: "Please confirm 120 cartons" })
    await field(dialog(p), "decision").selectOption("return")
    await save(p)
    await button(guest, "刷新").click()
    await expect(guest.locator(".cm-result")).toHaveText("待补正")
    await expect(guest.locator("main")).toContainText("Please confirm 120 cartons")
    await send(120)
    await open(p, "核收客户文件", { message: "Revised original collected" })
    await field(dialog(p), "decision").selectOption("accept")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已核收")
    await button(guest, "刷新").click()
    await expect(guest.locator(".cm-result")).toHaveText("已核收")
    await expect(guest.locator("main")).toContainText("Revised original collected")
    await expect(guest.locator("main")).toContainText("packing-119.txt")
    await expect(guest.locator("main")).toContainText("packing-120.txt")
    await fit(guest)
    await p.locator('.work-board a[href^="/documents/"]').first().click()
    await expect(p.locator("main")).toContainText("packing-120.txt")
    await expect(field(p, "packages")).toHaveValue("120")
  } finally {
    await guest.close()
  }
})

test("a service request follows one original through mobile upload and staff document review", async ({
  page: p,
  browser,
  add,
}) => {
  const { customer, job, identity } = await house(add)
  const g = await portal(browser, add, customer.id, ["track", "service", "documents"], [job.id])
  try {
    await g.setViewportSize({ width: 360, height: 760 })
    await link(g, job.number).click()
    await link(g, "本票服务").click()
    await open(g, "申请服务", {
      reference: "FILES-" + identity,
      subject: "核对装箱单",
      request: "请核对实际装箱件数",
      due_on: day(3),
    })
    await field(dialog(g), "kind").selectOption("issue")
    await save(g, "提交申请")
    await expect(g.locator(".cm-result")).toHaveText("待受理")
    const service = g.url()
    const path = "/work/service-cases/" + new URL(service).pathname.split("/").pop()
    await p.goto(path)
    await open(p, "指定原件补交", { message: "请补交有实际件数的装箱单", due: day(1) })
    await field(dialog(p), "kind").selectOption("packing")
    await save(p)
    await expect(p).toHaveURL(/\/work\/client-papers\/\d+$/)
    const paperwork = p.url()
    await expect(p.locator("h1 .badge")).toHaveText("等客户交件")
    await g.reload()
    await expect(g.locator(".cs-case .cm-entry")).toContainText("装箱单")
    await fit(g)
    await g.locator(".cs-case .cm-entry").click()
    await expect(g.locator("main")).toContainText("请补交有实际件数的装箱单")
    await open(g, "提交文件")
    await field(dialog(g), "file").setInputFiles({
      name: "final-boxes.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Packages: 120\nWeight: 220"),
    })
    await save(g, "提交文件")
    await expect(g.locator(".cm-result")).toHaveText("货代核收中")
    await g.getByRole("link", { name: /查看服务申请/ }).click()
    await expect(g).toHaveURL(service)
    await expect(g.locator(".cs-case .cm-entry")).toContainText("货代核收中")
    const checks = "/analytics?report=cases&metric=check&f_customer=" + customer.id
    const selected = p.locator(".mt-kpis [aria-pressed=true] b")
    await p.goto(checks)
    await expect(selected).toHaveText("1")
    await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
    await button(p, "追问报表").click()
    const prompt = dialog(p).getByLabel("业务问题")
    await prompt.fill("待核收或确认单证的工单按客户")
    await prompt.press("Enter")
    const answer = dialog(p).locator(".answer-basis").last()
    await expect(answer).toContainText("命中工单 · 1 / 1")
    await expect(answer.getByRole("link", { name: "查看命中工单" })).toHaveAttribute(
      "href",
      /include=positive/,
    )
    await answer.locator('a[href="' + path + '"]').click()
    await expect(p.locator("h1 .badge")).toHaveText("待核收原件")
    await p.setViewportSize({ width: 375, height: 780 })
    await button(p, "查看下一步").click()
    const receipt = dialog(p).locator(".answer-basis").last()
    await expect(receipt).toContainText("装箱单")
    await expect(receipt).toContainText("待核收")
    await expect(receipt.locator('a[href^="/tasks/"]')).toHaveCount(1)
    await fit(p)
    await link(receipt, "核对本次交件").click()
    await p.setViewportSize({ width: 1250, height: 860 })
    await expect(p).toHaveURL(paperwork)
    await open(p, "核收客户文件", { message: "已收到文件" })
    await field(dialog(p), "decision").selectOption("accept")
    await save(p)
    await p
      .locator('.work-board a[href="' + path + '"]')
      .first()
      .click()
    await expect(p.locator("h1 .badge")).toHaveText("待确认单证")
    await expect(button(p, "安排办理")).toHaveCount(0)
    await button(p, "查看下一步").click()
    await expect(dialog(p)).toContainText("待复核")
    await link(dialog(p), "复核关联单证").click()
    await expect(
      p.locator('.review-layout a[href="' + new URL(paperwork).pathname + '"]'),
    ).toContainText("V1")
    await expect(field(p, "packages")).toHaveValue("120")
    await fill(p, { note: "INTERNAL confidential count" })
    await button(p, "确认复核").click()
    await expect(p).toHaveURL(new RegExp(path + "$"))
    await expect(p.locator(".work-board")).toContainText("已复核")
    await open(p, "核对补件结果", { evidence: "INTERNAL matches 120" })
    await field(dialog(p), "edition").selectOption({ index: 1 })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("待受理")
    await expect(p.locator(".work-board")).toContainText("INTERNAL matches 120")
    await g.reload()
    await expect(g.locator(".cs-case .cm-entry")).toContainText("已核收")
    await expect(g.locator("main")).not.toContainText("INTERNAL")
    await fit(g)
    await p.goto("/work/service-cases?shipment=" + job.id)
    await link(p, "近30天工单分析").click()
    await expect(p).toHaveURL(new RegExp("f_job=" + job.id + "(?:&|$)"))
    await expect(selected).toHaveText("1")
    await p.getByLabel("分析指标").selectOption("check")
    await expect(selected).toHaveText("0")
    await p.getByLabel("分析指标").selectOption("duties")
    await expect(selected).toHaveText("5")
    await p.getByLabel("分析指标").selectOption("total")
    await expect(selected).toHaveText("1")
    await p.setViewportSize({ width: 375, height: 780 })
    await fit(p)
  } finally {
    await g.close()
  }
})

test("a new original expires a saved plan and the assistant returns to the existing duty", async ({
  page: p,
  browser,
  add,
}) => {
  const { customer, job, identity } = await house(add)
  const guest = await portal(browser, add, customer.id, ["track", "documents"], [job.id])
  try {
    await p.goto("/work/client-papers")
    await open(p, "请求客户补件", { due: day(2), message: "PRIVATE request text" })
    await lookup(p, "shipment", job.number)
    await lookup(p, "access", "Sea State " + identity)
    await field(dialog(p), "kind").selectOption("packing")
    await save(p, "保存")
    await expect(p.locator("h1 .badge")).toHaveText("等客户交件")
    const original = p.url()
    const before = await add("briefs", { shipment: job.id })
    const path = "/studio/" + before.id
    await p.goto(path)
    const pane = p.locator(".change-check")
    await expect(pane).toContainText("依据已核验")
    await link(guest, job.number).click()
    await link(guest, "本票补件").click()
    await guest.locator(".cm-entry").click()
    await open(guest, "提交文件")
    await field(dialog(guest), "file").setInputFiles({
      name: "actual.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Packages: 120\nWeight: 220"),
    })
    await save(guest, "提交文件")
    await expect(guest.locator(".cm-result")).toHaveText("货代核收中")
    await p.setViewportSize({ width: 390, height: 820 })
    await button(pane, "重新核验").click()
    await expect(pane).toContainText("原方案已失效")
    const delta = pane.locator(".change-fact").filter({ hasText: "客户交件" })
    await expect(delta.locator("s")).toContainText("等客户交件")
    await expect(delta).toContainText("待核收")
    await expect(delta).toContainText("V1")
    await expect(pane).not.toContainText("PRIVATE request text")
    await expect(pane.locator(".change-duty")).toHaveCount(1)
    await fit(p)
    await open(p, "按最新依据重算", { reason: "客户更正文件已到，核对实际资料" })
    await save(p, "按最新依据重算")
    await expect(p).not.toHaveURL(path)
    await expect(pane).toContainText("依据已核验")
    await expect(pane.locator(".change-duty")).toHaveCount(1)
    await button(pane, "查看下一步").click()
    await expect(dialog(p)).toContainText("待我方 1 项")
    await expect(dialog(p)).not.toContainText("PRIVATE")
    await link(dialog(p), "核对本次交件").click()
    await expect(p).toHaveURL(original)
    await expect(p.locator("h1 .badge")).toHaveText("待核收")
    await expect(p.locator("main")).toContainText("actual.txt")
    await fit(p)
  } finally {
    await guest.close()
  }
})
