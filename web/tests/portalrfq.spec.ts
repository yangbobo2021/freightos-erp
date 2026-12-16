// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"
import { portal } from "./client"
import { ask, preview, sample, supplier } from "./rfqSteps"
import {
  test,
  button,
  link,
  dialog,
  field,
  fit,
  fill,
  save,
  open,
  currentRecord,
  unique,
} from "./support"

test("customer and forwarder complete the same portal enquiry without sharing procurement", async ({
  page: p,
  browser,
  add,
}) => {
  test.setTimeout(100000)
  const customer = await add("customers", { name: "云桥印务 " + unique() })
  const buyer = await portal(browser, add, customer.id, ["quotes"])
  const errors: string[] = []
  buyer.on("pageerror", (e) => errors.push(e.message))
  try {
    await buyer.setViewportSize({ width: 375, height: 812 })
    await link(buyer, "发起询价").click()
    await fill(buyer, {
      subject: "空运出口 PVG - FRA QY-017",
      body: "普货 1 x LOOSE\n品名：纸张样品\n毛重：120 kg\n贸易条款：FCA\n请报机场到机场价格，含安检。",
    })
    await field(buyer, "file").setInputFiles({
      name: "pieces.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Packages: 15"),
    })
    await button(buyer, "核对本次资料").click()
    await expect(buyer.locator(".ci-preview")).toContainText("体积")
    await fit(buyer)
    await button(buyer, "提交询价").click()
    await expect(buyer.locator(".cm-result")).toHaveText("已提交")
    const id = Number(buyer.url().split("/").pop())
    const path = "/rfqs/" + id
    const state = async (stage: string) => {
      const r = await currentRecord(p, path)
      expect(r.stage).toBe(stage)
      return r
    }
    await p.goto(path)
    await expect(p.locator(".rq-profile")).toContainText("客户门户")
    expect((await state("review")).first_at).toBeNull()
    await button(p, "打开助手").click()
    const claim = await ask(p, "帮我认领这份询价")
    expect(claim.interaction.draft.action).toBe("rfqs.assign")
    await button(dialog(p), "预览影响").click()
    await expect(dialog(p).locator(".pf-preview")).toContainText("林远")
    await button(dialog(p), "确认执行").click()
    await expect(p.locator(".rq-profile")).toContainText("林远")
    await button(dialog(p), "收起助手").click()
    await link(p, "核对原件").click()
    await expect(p.locator(".client-reference")).toContainText("Vida")
    await expect(p.locator(".heading .subtitle")).toContainText("客户门户 · Vida")
    await open(p, "向客户提问")
    await expect(field(dialog(p), "message")).toHaveValue(/体积/)
    await fill(dialog(p), {
      message: "请补充 15 箱的体积或装箱明细，以便核算计费重和含安检价格。",
    })
    await save(p, "发布问题")
    const wait = await state("waiting")
    expect(wait.first_via).toBe("portal")
    await button(buyer, "刷新").click()
    await expect(buyer.locator(".ci-open")).toContainText("请补充 15 箱")
    await fit(buyer)
    await open(buyer, "回复或补充", { body: "请参照补充的装箱单。" })
    await field(dialog(buyer), "answers").check()
    await field(dialog(buyer), "replaces").check()
    await field(dialog(buyer), "file").setInputFiles(sample("02-packing.csv"))
    await save(buyer, "提交回复")
    await expect(buyer.locator(".ci-open")).toHaveCount(0)
    await expect(buyer.locator("main")).toContainText("已替代")
    expect((await state("supplement")).first_at).toBe(wait.first_at)
    await p.reload()
    await expect(p.locator(".heading .subtitle")).toContainText("客户门户 · Vida")
    await expect(p.locator(".enquiry-thread")).toContainText("已答复")
    await expect(field(p, "volume")).toHaveValue(/^1\.30*$/)
    await p.getByRole("checkbox", { name: "已核对原件、逐行换算及合计" }).check()
    await button(p, "确认复核").click()
    await expect(button(p, "创建报价")).toBeEnabled()
    await link(p, "询价进度").click()
    await expect(p.locator(".rq-profile")).toContainText("待询运价")
    await state("source")

    // The forwarder compares two private offers while the customer waits for a release.
    const low = await supplier(p, "江海代理", "Portfold Air", "2.50", "4", "562.50", "03-bid.txt")
    await save(p, "确认上传")
    await expect(button(low, "03-bid.txt")).toBeVisible()
    const fast = await supplier(p, "远帆代理", "Portfold Express", "2.80", "2", "627.60", "04-bid.txt")
    await save(p, "确认上传")
    await expect(button(fast, "04-bid.txt")).toBeVisible()
    await state("price")
    await button(p, "辅助比选").click()
    const options = await ask(p, "比选这份询价的供应商回价")
    expect(options.answer).toContain("早 2 天")
    expect(options.answer).toContain("多 USD 65.10")
    await button(dialog(p), "收起助手").click()
    await button(low, "用回价起草报价").click()
    await fill(dialog(p), {
      sell: "4.00",
      customer_terms: "机场到机场，含安检，不含提送货。舱位另行确认。",
      evidence: "内部成本复核 QY-017",
    })
    await preview(p)
    await expect(dialog(p).locator(".rq-impact")).toContainText("USD 305.50")
    await save(p, "确认执行")
    await expect(p).toHaveURL(/\/quotes\/\d+$/)
    const q = await currentRecord(p, new URL(p.url()).pathname)
    await state("approval")
    await open(p, "批准报价")
    await save(p)
    expect((await state("release")).issued_at).toBeNull()
    const beforeIssue = buyer.waitForResponse(
      (r) => new URL(r.url()).pathname === "/api/client/inquiries/" + id + "/",
    )
    await button(buyer, "刷新").click()
    expect((await (await beforeIssue).json()).offers).toEqual([])
    await expect(buyer.locator("main")).not.toContainText(q.number)
    await open(p, "发布到客户门户", { evidence: "已复核本人授权 QY-017" })
    await expect(dialog(p)).toContainText("Vida")
    await save(p, "确认发布")
    await expect(p.locator(".client-events")).toContainText("已复核本人授权")
    const release = await state("feedback")
    expect(release.issued_at).toBeTruthy()
    await button(buyer, "刷新").click()
    await buyer.locator(".cm-entry", { hasText: q.number }).click()
    await expect(buyer.locator(".cp-total")).toContainText("USD 868.00")
    await expect(buyer.locator("main")).toContainText("含安检")

    // Check the actual customer download separately from what the portal renders.
    const hidden =
      /江海代理|远帆代理|仅内部核价|已复核本人授权|内部成本复核|562\.50|627\.60|305\.50|margin|buy/
    await expect(buyer.locator("main")).not.toContainText(hidden)
    const download = buyer.waitForEvent("download")
    await button(buyer, "下载原版 · JSON").click()
    const raw = readFileSync(await (await download).path())
    const hash = createHash("sha256").update(raw).digest("hex")
    expect(raw.toString()).not.toMatch(hidden)
    const copy = JSON.parse(raw.toString())
    expect(copy.number).toBe(q.number)
    expect(copy.totals).toEqual({ USD: "868.00" })
    expect(copy.lines).toEqual([
      expect.objectContaining({
        units: "217.000",
        price: "4.00",
        total: "868.00",
      }),
    ])
    await expect(buyer.locator(".file-hash")).toContainText(hash)
    await fit(buyer)

    // Receipt and acceptance are distinct events. Only staff can convert the job.
    await open(buyer, "确认收悉", { note: "已请采购同事复核。" })
    await save(buyer, "确认收悉")
    await expect(buyer.locator(".cm-result")).toContainText("已收悉")
    expect((await state("feedback")).shipment).toBeNull()
    await open(buyer, "接受报价", {
      note: "PO-017 同意 USD 868，15 箱按约转单，舱位另行确认。",
    })
    await expect(dialog(buyer)).toContainText("订舱以实际确认为准")
    await fit(buyer)
    await save(buyer, "接受报价")
    await expect(buyer.locator(".cm-result")).toContainText("已接受")
    expect((await state("accepted")).shipment).toBeNull()
    await p.reload()
    await expect(p.locator(".client-events")).toContainText("PO-017")
    await expect(p.locator(".client-events")).toContainText("Vida")
    await open(p, "确认成交并转单", {
      evidence: "授权联系人已确认 PO-017，核对委托后转单",
    })
    await save(p)
    await expect(p).toHaveURL(/\/shipments\/\d+$/)
    const won = await state("won")
    expect(won.shipment.id).toEqual(Number(p.url().split("/").pop()))
    expect(won.bids).toHaveLength(2)
    await link(buyer, "我的报价").first().click()
    await expect(buyer.locator(".cm-result")).toContainText("已转单")
    await expect(buyer.locator("main")).not.toContainText(hidden)
    await fit(buyer)
    expect(errors).toEqual([])
  } finally {
    await buyer.close()
  }
})
