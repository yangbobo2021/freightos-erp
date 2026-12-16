// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { readFileSync } from "node:fs"
import { fileURLToPath } from "node:url"
import { day } from "../src/labels"
import {
  button,
  colleague,
  currentRecord,
  dialog,
  field,
  fill,
  fit,
  link,
  open,
  save,
  test,
  unique,
} from "./support"

const sample = (name: string) =>
  fileURLToPath(new URL("../../docs/rfq-practice/" + name, import.meta.url))
const phone = { width: 375, height: 812 }
const desktop = { width: 1440, height: 960 }
async function capture(p: Page, key: string) {
  await fit(p)
  if (process.env.PORTFOLD_RFQ_SCREENSHOTS)
    await p.screenshot({ path: test.info().outputPath(key + ".png"), animations: "disabled" })
}

async function checkRelatedVersion(p: Page, change: () => Promise<unknown>) {
  const path = new URL(p.url()).pathname
  const [kind, id] = path.slice(1).split("/")
  const before = await currentRecord(p, path)
  const next = p.waitForRequest((r) => {
    const { pathname, searchParams } = new URL(r.url())
    return (
      pathname === "/api/briefs/related/" &&
      searchParams.get("kind") === kind &&
      searchParams.get("target") === id
    )
  })
  await change()
  const version = new URL((await next).url()).searchParams.get("version")
  expect(Number(version)).toBeGreaterThan(before.version)
  expect(Number(version)).toBe((await currentRecord(p, path)).version)
}

async function preview(p: Page) {
  const response = p.waitForResponse(
    (r) => r.url().endsWith("/api/actions/preview/") && r.request().method() === "POST",
  )
  await button(dialog(p), "预览影响").click()
  const value = await response
  expect(value.ok(), (await value.text()).slice(0, 250)).toBeTruthy()
  await expect(dialog(p).locator(".rq-impact")).toBeVisible()
  return value.json()
}
async function act(p: Page) {
  await preview(p)
  await save(p, "确认执行")
}
async function ask(p: Page, text: string) {
  const panel = dialog(p)
  await panel.getByLabel("业务问题").fill(text)
  const reply = p.waitForResponse(
    (r) => r.url().endsWith("/api/assist/") && r.request().method() === "POST",
  )
  await button(panel, "提问").click()
  const value = await reply
  expect(value.ok(), (await value.text()).slice(0, 250)).toBeTruthy()
  return value.json()
}

async function supplier(
  p: Page,
  name: string,
  carrier: string,
  rate: string,
  days: string,
  expected: string,
  file: string,
) {
  await open(p, "登记供应商询价", {
    supplier: name,
    service: "机场到机场",
    evidence: "QY-017 询价邮件 " + name,
  })
  await act(p)
  const bid = p.locator(".rq-bid").filter({ hasText: name })
  await button(bid, "登记回价").click()
  await fill(dialog(p), {
    carrier,
    buy: rate,
    transit_days: days,
    valid_until: day(12),
    conditions: "仅内部核价",
    evidence: "书面确认 " + file,
  })
  await field(dialog(p), "currency").selectOption("USD")
  await button(dialog(p), "添加采购附加费").click()
  await fill(dialog(p), { extra_item: "安检", extra_buy: "20.00" })
  await preview(p)
  // 1.3 m³ at 6,000 cm³/kg rounds up to 217 kg, above the 120 kg gross weight.
  await expect(dialog(p).locator(".rq-impact")).toContainText("217.000")
  await expect(dialog(p).locator(".rq-impact")).toContainText(expected)
  await save(p, "确认执行")
  await expect(bid).toContainText("USD " + expected)
  await bid.locator("summary").click()
  await button(bid, "上传回价原件").click()
  await fill(dialog(p), { evidence: "原始回价" })
  await field(dialog(p), "file").setInputFiles(sample(file))
  return bid
}

test("an air export enquiry moves through a reviewed AI claim and supplier costing into one customer job", async ({
  page: p,
  add,
}) => {
  test.setTimeout(90000)
  const key = unique(),
    customer = "云桥印务 " + key,
    email = "team-" + key + "@example.org"
  await add("customers", { name: customer, email })
  await p.goto("/")
  await link(p.locator(".rail .nav-set").first(), "客户询价").click()
  await expect(p.locator("h1")).toHaveText("客户询价")
  await open(p, "新建询价")
  await button(dialog(p), "导入 .eml").click()
  const message = readFileSync(sample("01-enquiry.eml"), "utf8").replace("rfq-qy017@example.org", email)
  await field(dialog(p), "file").setInputFiles({
    name: "01-enquiry.eml",
    mimeType: "message/rfc822",
    buffer: Buffer.from(message),
  })
  await save(p, "保存")
  await expect(p.locator(".rq-profile")).toContainText("待认领")
  const path = new URL(p.url()).pathname
  const start = await currentRecord(p, path)
  expect(start.attachment_count).toBe(1)
  expect(start.first_at).toBeNull()
  expect(start.owner).toBeNull()
  await capture(p, "unclaimed")
  await button(p, "打开助手").click()
  const details = await ask(p, "这条询价还缺什么？帮我起草追问")
  expect(details.proof.rfq.id).toBe(start.id)
  expect(details.answer).toContain("体积")
  const proposal = await ask(p, "帮我认领这份询价")
  expect(proposal.interaction.draft.action).toBe("rfqs.assign")
  const chat = dialog(p)
  await expect(chat.locator(".pf-brief").first()).toContainText(start.number)
  await expect(field(chat, "basis")).toHaveCount(0)
  await button(chat, "预览影响").click()
  await expect(chat.locator(".pf-preview")).toContainText("林远")
  await expect(chat.locator(".pf-preview .pf-impact").first()).toContainText("林远")
  await expect(chat.locator(".pf-preview summary")).toHaveText("核对操作明细")
  expect((await currentRecord(p, path)).owner).toBeNull()
  await chat.locator(".pf-preview").scrollIntoViewIfNeeded()
  await capture(p, "claim-preview")
  await button(chat, "确认执行").click()
  await expect(p.locator(".rq-profile")).toContainText("林远")
  await button(chat, "收起助手").click()
  await open(p, "已向客户追问", { evidence: "业务部邮件 " + key, next_step: "核对体积和交付时限" })
  await act(p)
  await expect(p.locator(".rq-profile")).toContainText("待客户补充")
  await p.setViewportSize(phone)
  await capture(p, "follow-up")
  await open(p, "登记补件", { evidence: "客户装箱单 " + key, body: "请参考最终装箱明细。" })
  await field(dialog(p), "file").setInputFiles(sample("02-packing.csv"))
  await save(p, "保存补件")
  await expect(p.locator(".rq-profile")).toContainText("补件待核对")
  await link(p, "核对原件").click()
  await expect(field(p, "volume")).toHaveValue("1.300")
  await expect(field(p, "weight")).toHaveValue("120")
  await p.getByRole("checkbox", { name: "已核对原件、逐行换算及合计" }).check()
  const candidate = p.locator(".suggestions button").filter({ hasText: customer })
  if (await candidate.isVisible()) await candidate.click()
  await checkRelatedVersion(p, () => button(p, "确认复核").click())
  await expect(button(p, "创建报价")).toBeEnabled()
  await link(p, "询价进度").click()
  await expect(p.locator(".rq-profile")).toContainText("待询运价")
  await p.setViewportSize(desktop)
  const low = await supplier(p, "江海代理", "Portfold Air", "2.50", "4", "562.50", "03-bid.txt")
  // Hold the real refresh while a second supplier would otherwise use the old file.
  let release!: () => void
  const held = new Promise<void>((done) => {
    release = done
  })
  await p.route(
    "**/api" + path + "/",
    async (route) => {
      await held
      await route.continue()
    },
    { times: 1 },
  )
  try {
    await save(p, "确认上传")
    await expect(button(p, "登记供应商询价")).toBeDisabled()
    await expect(button(p, "用回价起草报价")).toBeDisabled()
    await expect(p.getByText("正在更新询价，请稍候。", { exact: true })).toBeVisible()
  } finally {
    release()
  }
  await expect(button(p, "登记供应商询价")).toBeEnabled()
  await expect(button(low, "03-bid.txt")).toBeVisible()
  await low.locator("summary").click()
  const fast = await supplier(p, "远帆代理", "Portfold Express", "2.80", "2", "627.60", "04-bid.txt")
  await save(p, "确认上传")
  await expect(button(fast, "04-bid.txt")).toBeVisible()
  await fast.locator("summary").click()
  await expect(low).toContainText("同组最低")
  await expect(fast).toContainText("同组最快")
  await button(p, "辅助比选").click()
  const compare = "比选这份询价的供应商回价"
  await expect(dialog(p).getByLabel("业务问题")).toHaveValue(compare)
  const comparison = await ask(p, compare)
  expect(comparison.answer).toContain("早 2 天")
  expect(comparison.answer).toContain("多 USD 65.10")
  for (const value of ["同组最低", "同组最快", "562.50", "627.60"])
    await expect(dialog(p)).toContainText(value)
  await capture(p, "sourcing")
  await dialog(p).getByRole("link").filter({ hasText: "江海代理" }).click()
  await expect(low).toHaveAttribute("aria-current", "true")
  await expect(button(low, "03-bid.txt")).toBeVisible()
  await expect(button(fast, "04-bid.txt")).not.toBeVisible()
  await button(dialog(p), "收起助手").click()
  await low.locator("summary").click()
  await p.setViewportSize(phone)
  await button(p, "打开助手").click()
  await dialog(p).getByRole("link").filter({ hasText: "远帆代理" }).click()
  await expect(dialog(p)).not.toBeVisible()
  await expect(fast).toHaveAttribute("aria-current", "true")
  await expect(button(fast, "04-bid.txt")).toBeVisible()
  await expect(button(low, "03-bid.txt")).not.toBeVisible()
  await capture(p, "bid-proof")
  await p.setViewportSize(desktop)
  await button(low, "用回价起草报价").click()
  await fill(dialog(p), {
    sell: "4.00",
    customer_terms: "机场到机场，含安检",
    evidence: "符合交期及利润要求",
  })
  await preview(p)
  await expect(dialog(p).locator(".rq-impact .rq-three")).toContainText("USD 868.00")
  await expect(dialog(p).locator(".rq-impact .rq-three")).toContainText("USD 305.50")
  await capture(p, "quote-preview")
  await save(p, "确认执行")
  await expect(p).toHaveURL(/\/quotes\/\d+$/)
  await open(p, "批准报价")
  await checkRelatedVersion(p, () => save(p))
  await expect(p.locator("article.only-print")).toContainText("868.00")
  await expect(p.locator("article.only-print")).not.toContainText("江海代理")
  await expect(p.locator("article.only-print")).not.toContainText("远帆代理")
  await expect(p.locator("article.only-print")).not.toContainText("仅内部核价")
  await open(p, "登记出具报价", { evidence: "已邮件发送 " + key })
  await save(p, "登记出具")
  await open(p, "登记客户反馈", { evidence: readFileSync(sample("05-customer.txt"), "utf8") })
  await field(dialog(p), "kind").selectOption("accepted")
  await save(p, "保存反馈")
  await expect(p.locator(".client-reply")).toContainText("客户已接受")
  await link(p, "查看询价与采购依据").click()
  await expect(p.locator(".rq-profile")).toContainText("接受待转单")
  expect((await currentRecord(p, path)).shipment).toBeNull()
  await p.locator(".rq-quote").click()
  await open(p, "确认成交并转单", { evidence: "正式委托 " + key })
  await save(p)
  await expect(p).toHaveURL(/\/shipments\/\d+$/)
  const job = Number(new URL(p.url()).pathname.split("/").pop())
  const after = await currentRecord(p, path)
  expect(after.shipment.id).toBe(job)
  expect(after.bids).toHaveLength(2)
  expect(after.attachment_count).toBe(2)
  expect(after.stage).toBe("won")
  expect(after.first_via).toBe("external")
  expect(after.issued_at).toBeTruthy()
  await p.goto("/rfqs?q=" + key)
  await expect(p.locator("a.rq-row")).toHaveCount(1)
  await button(p, "成交复盘").click()
  await expect(p.locator(".rq-totals")).toContainText("100%")
  await expect(p.locator(".rq-group").last()).toContainText("林远")
  await capture(p, "conversion")
  await p.setViewportSize(phone)
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  await expect(p.locator(".rq-totals")).toContainText("Converted")
  await capture(p, "mobile-review")
  await p.locator("a.rq-row").click()
  await expect(p.locator(".rq-progress")).toContainText(after.shipment.number)
  await expect(p.locator(".rq-quotes a.primary")).toHaveAttribute("href", "/shipments/" + job)
  await capture(p, "mobile-sale")
})

test("an ocean import keeps the promised clock and original owner when a manager reopens a loss", async ({
  page: p,
  add,
  browser,
}) => {
  const id = unique()
  const original = await currentRecord(p, "/rfqs/policy")
  const admin = original.staff.find((m: { name: string }) => m.name === "林远")
  await p.goto("/rfqs")
  await open(p, "时限与分派", { reply_minutes: "45", reason: "海运进口在中国区值班" })
  await button(dialog(p), "添加分派规则").click()
  const route = dialog(p).locator(".rq-route-edit select")
  await route.nth(0).selectOption("ocean")
  await route.nth(1).selectOption("import")
  await route.nth(2).selectOption(String(admin.id))
  await capture(p, "routing")
  await save(p, "保存新规则")
  let path: string
  try {
    const item = await add("inbox", {
      subject: "海运进口 NLRTM → CNSHA " + id,
      body: "海运进口 1 x 20GP 普货，请报运价。",
    })
    path = "/rfqs/" + item.id
  } finally {
    const { version } = await currentRecord(p, "/rfqs/policy")
    const { reply_minutes, price_minutes, warning_minutes, routes } = original
    await add("rfqs/configure", {
      version,
      reply_minutes,
      price_minutes,
      warning_minutes,
      routes,
      reason: "完成交接",
    })
  }
  await p.goto(path)
  const before = await currentRecord(p, path)
  expect(before.owner).toBe(admin.id)
  expect(Date.parse(before.reply_due) - Date.parse(before.received_at)).toBe(45 * 60000)
  await expect(p.locator(".rq-profile")).toContainText("林远")
  await open(p, "登记流失", { evidence: "客户确认因回复时间过长已委托其他方" })
  await field(dialog(p), "reason").selectOption("response")
  await act(p)
  await expect(p.locator(".rq-profile")).toContainText("已流失")
  await expect(button(p, "登记跟进")).toHaveCount(0)
  const peer = await colleague(browser, add, "service")
  try {
    await peer.goto("/rfqs?q=" + id)
    await expect(peer.locator("a.rq-row")).toHaveCount(1)
    await expect(button(peer, "成交复盘")).toHaveCount(0)
    await expect(button(peer, "时限与分派")).toHaveCount(0)
    await peer.locator("a.rq-row").click()
    await expect(peer.locator(".rq-profile")).toContainText("已流失")
    await expect(button(peer, "重新跟进")).toHaveCount(0)
    await expect(peer.locator("#suppliers")).toHaveCount(0)
    await expect(peer.locator("main")).not.toContainText("已委托其他方")
    const service = await currentRecord(peer, path)
    for (const k of ["basis", "bids", "offers", "events", "staff", "loss"])
      expect(service).not.toHaveProperty(k)
  } finally {
    await peer.close()
  }
  await p.setViewportSize(phone)
  await open(p, "重新跟进", { evidence: "客户改期要求重新报价", next_step: "核对新的交期" })
  await expect(field(dialog(p), "owner")).toHaveValue(String(admin.id))
  await preview(p)
  await button(dialog(p), "返回修改").click()
  await expect(field(dialog(p), "next_step")).toHaveValue("核对新的交期")
  await fill(dialog(p), { next_step: "复查运价及舱位" })
  await act(p)
  await expect(p.locator(".rq-profile")).toContainText("待核对")
  const reopened = await currentRecord(p, path)
  expect(reopened.owner).toBe(before.owner)
  expect(reopened.reply_due).toBe(before.reply_due)
  expect(reopened.first_at).toBeNull()
  expect(reopened.events.map((e: { kind: string }) => e.kind).sort()).toEqual(["lost", "reopen"])
  expect(reopened.follow).toBe("复查运价及舱位")
  await capture(p, "reopened")
})

test("two sales desks preview the same air import but only one claim reaches the live file", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique()
  const item = await add("inbox", { subject: "空运进口 FRA → PVG " + key, body: "空运进口 30 kg 普货" })
  const path = "/rfqs/" + item.id
  const peer = await colleague(browser, add, "sales")
  try {
    await peer.setViewportSize(phone)
    await p.goto(path)
    await peer.goto(path)
    await open(p, "认领询价")
    await open(peer, "认领询价")
    await preview(p)
    const plan = await preview(peer)
    await save(p, "确认执行")
    await expect(p.locator(".rq-profile")).toContainText("林远")
    const response = peer.waitForResponse(
      (r) => r.url().endsWith("/api/actions/" + plan.uid + "/") && r.request().method() === "POST",
    )
    await button(dialog(peer), "确认执行").click()
    expect((await response).status()).toBe(409)
    await expect(dialog(peer).getByRole("alert")).toBeVisible()
    await expect(button(dialog(peer), "确认执行")).toHaveCount(0)
    await expect(button(dialog(peer), "关闭并刷新询价")).toBeEnabled()
    await capture(peer, "concurrent-claim")
    await button(dialog(peer), "复核已填内容").click()
    await expect(field(dialog(peer), "evidence")).toHaveValue("本人接手并跟进此询价")
    const final = await currentRecord(peer, path)
    expect(final.owner_name).toBe("林远")
    expect(final.events.map((e: { kind: string }) => e.kind)).toEqual(["assign"])
    await button(dialog(peer), "关闭并刷新询价").click()
    await expect(dialog(peer)).not.toBeVisible()
    await expect(peer.locator(".rq-profile")).toContainText("林远")
    await expect(button(peer, "认领询价")).toHaveCount(0)
    await expect(button(peer, "转交询价")).toHaveCount(0)
  } finally {
    await peer.close()
  }
})

test("paste a request into the assistant and review the original before starting any clocks", async ({
  page: p,
  add,
}) => {
  void add
  const before = (await currentRecord(p, "/rfqs")).count
  const key = unique()
  const message =
    "发件人：first-" +
    key +
    "@example.org\n主题：空运出口 " +
    key +
    "\nPVG → FRA 普货 1 x LOOSE\n毛重：210 kg\n请发报价并立即订舱"
  await p.goto("/rfqs")
  await button(p, "用助手收件").click()
  const panel = dialog(p)
  await expect(button(panel, "本地收件")).toBeDisabled()
  const text = panel.getByLabel("业务问题")
  await expect(text).toHaveValue("登记客户询价：")
  const response = await ask(p, (await text.inputValue()) + message)
  expect(response.mode).toBe("local")
  expect(response.model_calls).toBeUndefined()
  expect(response.interaction.draft.action).toBe("inbox.create")
  await expect(field(panel, "body")).toHaveValue(message)
  await expect(field(panel, "sender")).toHaveValue("first-" + key + "@example.org")
  await expect(field(panel, "subject")).toHaveValue("空运出口 " + key)
  await fill(panel, { subject: "德国客户空运出口 " + key })
  await capture(p, "intake-draft")
  await button(panel, "预览影响").click()
  const previewCard = panel.locator(".pf-preview .pf-statement")
  await expect(previewCard).toContainText("德国客户空运出口 " + key)
  await expect(previewCard).toContainText("CNPVG → DEFRA")
  await expect(previewCard).toContainText("60 分钟")
  await expect(previewCard).toContainText("210")
  await expect(previewCard).toContainText("业务方向")
  await expect(previewCard).not.toContainText("收付")
  await expect(previewCard).not.toContainText("source_hash")
  await panel.locator(".pf-preview").scrollIntoViewIfNeeded()
  await capture(p, "intake-preview")
  expect((await currentRecord(p, "/rfqs")).count).toBe(before)
  await button(panel, "确认执行").click()
  await expect(p).toHaveURL(/\/rfqs\/\d+$/)
  await expect(p.locator("h1")).toContainText("德国客户空运出口 " + key)
  const entry = await currentRecord(p, new URL(p.url()).pathname)
  expect(entry.first_at).toBeNull()
  expect(entry.issued_at).toBeNull()
  expect(entry.shipment).toBeNull()
  expect(entry.offers).toHaveLength(0)
  expect(entry.reply_due).toBeTruthy()
  const original = await currentRecord(p, "/inbox/" + entry.id)
  expect(original.body).toBe(message)
  await button(panel, "收起助手").click()
  await link(p, "核对原件").click()
  await expect(field(p, "weight")).toHaveValue("210")
  expect((await currentRecord(p, "/rfqs")).count).toBe(before + 1)
})
