// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  currentRecord,
  link,
  dialog,
  field,
  fill,
  open,
  save,
  fit,
  unique,
} from "./support"
import { portal } from "./client"

test("a client checks an air request and answers a specific question from operations", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique(),
    customer = await add("customers", { name: "North Sound " + id })
  const guest = await portal(browser, add, customer.id, ["quotes"])
  try {
    await guest.setViewportSize({ width: 375, height: 780 })
    await link(guest, "发起询价").click()
    await fill(guest, {
      subject: "空运出口 PVG - FRA " + id,
      body: "普货 1 x LOOSE\n品名：展示样品\n毛重：100 kg",
    })
    await field(guest, "file").setInputFiles({
      name: "piece.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Packages: 18"),
    })
    await button(guest, "核对本次资料").click()
    await expect(guest.locator(".ci-preview")).toContainText("CNPVG")
    await expect(guest.locator(".ci-preview")).toContainText("体积")
    await fit(guest)
    await button(guest, "提交询价").click()
    await expect(guest.locator(".cm-result")).toHaveText("已提交")
    const inquiry = guest.url().split("/").pop()
    await p.goto("/rfqs/" + inquiry)
    await expect(p.locator(".rq-profile")).toContainText("客户门户")
    await link(p, "核对原件").click()
    await expect(p.locator(".heading .subtitle")).toContainText("客户门户 · Vida")
    await expect(p.locator(".client-reference")).toContainText("Vida")
    await open(p, "向客户提问")
    await expect(field(dialog(p), "message")).toHaveValue(/体积/)
    await button(dialog(p), "英文建议").click()
    await expect(field(dialog(p), "message")).toHaveValue(/volume/)
    await save(p, "发布问题")
    const progress = await currentRecord(p, "/rfqs/" + inquiry)
    expect(progress.first_via).toBe("portal")
    expect(progress.stage).toBe("waiting")
    await button(guest, "刷新").click()
    await expect(guest.locator(".ci-open")).toContainText("volume")
    await open(guest, "回复或补充", { body: "Please replace the attached list. Volume: 2.1" })
    await field(dialog(guest), "answers").check()
    await field(dialog(guest), "replaces").check()
    await field(dialog(guest), "file").setInputFiles({
      name: "final.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Packages: 18\nVolume: 2.1"),
    })
    await save(guest, "提交回复")
    await expect(guest.locator(".ci-open")).toHaveCount(0)
    await expect(guest.locator("main")).toContainText("已替代")
    await expect(guest.locator("main")).toContainText("final.txt")
    await fit(guest)
    await p.reload()
    await expect(p.locator(".enquiry-thread")).toContainText("已答复")
    await expect(p.locator(".enquiry-thread")).toContainText("Volume: 2.1")
    await expect(field(p, "volume")).toHaveValue("2.1")
    await link(p, "询价进度").click()
    await expect(p.locator(".rq-profile")).toContainText("补件待核对")
    expect((await currentRecord(p, "/rfqs/" + inquiry)).first_at).toBe(progress.first_at)
  } finally {
    await guest.close()
  }
})
