// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Browser, type Page } from "@playwright/test"
import { day } from "../src/labels"
import { test, button, currentRecord, dialog, field, fit, unique, type Add, colleague } from "./support"

async function job(add: Add) {
  const identity = unique()
  const customer = await add("customers", { name: "晨港电气 " + identity, terms_days: 75 })
  const shipment = await add("shipments", {
    customer: customer.id,
    origin: "CNPVG",
    destination: "USLAX",
    mode: "air",
    direction: "export",
    equipment: "LOOSE",
    quantity: 1,
    reference: "PO-" + identity,
    goods: "变频控制器",
    incoterm: "DDP",
    weight: "468.25",
  })
  return { ...shipment, identity }
}
async function phone(browser: Browser) {
  const p = await browser.newPage({
    viewport: { width: 375, height: 812 },
    isMobile: true,
    hasTouch: true,
  })
  const session = await (await p.request.get("/api/session/")).json()
  const login = await p.request.post("/api/session/", {
    headers: { "X-CSRFToken": session.csrf },
    data: { username: "lin.test", password: process.env.PORTFOLD_TEST_RUN_PASSWORD, action: "login" },
  })
  expect(login.ok()).toBeTruthy()
  return p
}
async function ask(p: Page, text: string) {
  const input = dialog(p).getByLabel("业务问题")
  await input.fill(text)
  const network = p.waitForResponse(
    (r) => r.url().endsWith("/api/assist/") && r.request().method() === "POST",
  )
  await input.press("Enter")
  const result = await network
  expect(result.ok(), (await result.text()).slice(0, 240)).toBeTruthy()
  await expect(dialog(p).locator(".pf-head")).not.toContainText("正在保存")
  return result.json()
}
async function snapshot(p: Page, name: string) {
  if (process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1")
    await p.screenshot({ path: "../.local/companion-" + name + ".png", animations: "disabled" })
}
async function resume(p: Page, text: string) {
  await p.goto("/tasks")
  await button(p, "打开助手").click()
  await button(dialog(p), "记录").click()
  await dialog(p).getByLabel("搜索对话").fill(text)
  await dialog(p).locator(".pf-history .pf-row").filter({ hasText: text }).first().click()
  await expect(dialog(p).locator(".pf-head")).toContainText(text)
}
test("Desk stays interactive through selection, an editable draft and a phone confirmation", async ({
  page: p,
  browser,
  add,
}) => {
  const row = await job(add)
  const title = "核对主分单 " + row.identity
  await p.goto("/shipments?q=" + row.number)
  await button(p, "打开助手").click()
  const panel = dialog(p)
  await expect(panel).toHaveAttribute("aria-modal", "false")
  const width = await panel.evaluate((e) => e.clientWidth)
  await panel.getByRole("separator").press("ArrowLeft")
  await expect.poll(() => panel.evaluate((e) => e.clientWidth)).toBeGreaterThan(width)
  await p.getByLabel("运输方式", { exact: true }).selectOption("air")
  await p.getByRole("checkbox", { name: "选中 " + row.number }).check()
  await expect(panel.locator(".context-line")).toContainText("已选 1 条")
  const selected = panel.getByRole("region", { name: "当前单票" })
  await expect(selected).toContainText(row.number)
  await expect(selected).toContainText("PO-" + row.identity)
  await expect(selected).toContainText("USLAX")
  await fit(p)
  await snapshot(p, "desk")
  await button(panel, "收起助手").click()
  await expect(panel).not.toBeVisible()
  await button(p, "打开助手").click()
  const result = await ask(p, "为这票创建明天到期的紧急任务：" + title)
  expect(result.interaction.level).toBe(3)
  await expect(field(panel, "title")).toHaveValue(title)
  await panel.getByLabel("工作笔记").fill("请先核对客户确认的件数")
  await field(panel, "notes").fill("目标 48 件")
  await button(panel, "生成核对步骤").click()
  await button(panel, "预览影响").click()
  await expect(panel.locator(".pf-preview")).toContainText("目标 48 件")
  await snapshot(p, "desk-preview")
  const mobile = await phone(browser)
  try {
    await resume(mobile, title)
    const sheet = dialog(mobile)
    expect(await sheet.evaluate((e) => e.getBoundingClientRect().top)).toBeGreaterThan(60)
    await button(sheet, "全屏办理").click()
    await expect(sheet).toHaveClass(/pf-full/)
    await expect(sheet.getByLabel("工作笔记")).toHaveValue("请先核对客户确认的件数")
    await expect(sheet.locator(".pf-preview")).toContainText("目标 48 件")
    const name = (await (await mobile.request.get("/api/session/")).json()).user.name
    await expect(sheet.locator(".pf-preview")).toContainText(name)
    await expect(sheet.locator(".pf-preview")).toContainText(row.number)
    await expect(sheet.locator(".pf-preview")).toContainText("紧急")
    await expect(sheet.locator(".pf-preview")).not.toContainText("high")
    await fit(mobile)
    await button(sheet, "确认执行").scrollIntoViewIfNeeded()
    await snapshot(mobile, "phone-confirm")
    await button(sheet, "确认执行").click()
    await expect(sheet).toContainText("已执行")
    await button(panel, "确认执行").click()
    await expect(panel).toContainText("已执行")
    const saved = await currentRecord(p, "/threads/" + result.work.uid)
    expect(saved.turns.filter((v: { kind: string }) => v.kind === "executed")).toHaveLength(1)
    expect(saved.step).toBe(1)
    const ref = saved.references.find((v: { kind: string }) => v.kind === "tasks")
    expect((await currentRecord(p, "/tasks/" + ref.id)).notes).toBe("目标 48 件")
    await button(sheet, "底部助手").click()
    await button(sheet, "关闭").click()
    await expect(sheet).not.toBeVisible()
    await fit(mobile)
  } finally {
    await mobile.close()
  }
})

test("A mobile working note and selection resume with a visible difference and evidence", async ({
  browser,
  page: p,
  add,
}) => {
  const row = await job(add)
  const mobile = await phone(browser)
  const title = "核查更正 " + row.identity
  try {
    await mobile.goto("/shipments/" + row.id)
    await button(mobile, "打开助手").click()
    const panel = dialog(mobile)
    await button(panel, "办理").click()
    await panel.getByLabel("任务名称", { exact: true }).fill(title)
    await panel.getByLabel("工作笔记").fill("等仓库回执")
    await button(panel, "保存进度").click()
    await expect(panel.locator(".pf-head")).toContainText(title)
    await button(panel, "对话").click()
    await panel.getByLabel("业务问题").fill("到货差异是否已解决")
    await button(panel, "关闭").click()
    await expect(panel).not.toBeVisible()
  } finally {
    await mobile.close()
  }
  const profile = await (await p.request.get("/api/session/")).json()
  const result = await p.request.patch("/api/shipments/" + row.id + "/", {
    headers: {
      "X-CSRFToken": profile.csrf,
      "X-Workspace": String(
        profile.workspaces.find((s: { name: string }) => s.name === "澜桥物流验收").id,
      ),
      "If-Match": String(row.version),
    },
    data: { reference: "NEW-" + row.identity },
  })
  expect(result.ok()).toBeTruthy()
  await resume(p, title)
  const panel = dialog(p)
  await expect(panel.getByLabel("业务问题")).toHaveValue("到货差异是否已解决")
  await button(panel, "证据").click()
  await expect(panel.locator(".pf-snapshot")).toContainText("PO-" + row.identity)
  await expect(panel.locator(".pf-snapshot")).toContainText("NEW-" + row.identity)
  await expect(panel.locator(".pf-trail")).toContainText("校验通过")
  await expect(panel.locator(".pf-trail")).toContainText(title)
  await snapshot(p, "differences")
  await panel.getByLabel("读取版本").selectOption("1")
  await expect(panel.locator(".pf-trail")).toContainText("与最新记录的差异")
  await fit(p)
})
test("Transfer a selected air shipment without copying a private note to the next operator", async ({
  browser,
  page: p,
  add,
}) => {
  const row = await job(add)
  const next = await colleague(browser, add, "ops")
  const note = "请核对航班 " + row.identity
  try {
    await p.goto("/shipments/" + row.id)
    await button(p, "打开助手").click()
    const panel = dialog(p)
    await button(panel, "办理").click()
    await panel.getByLabel("工作笔记").fill("不转交的备忘")
    await button(panel, "保存进度").click()
    await panel.locator(".pf-handoff summary").click()
    const name = (await (await next.request.get("/api/session/")).json()).user.username
    const members = await currentRecord(p, "/team")
    await panel
      .getByLabel("接收同事")
      .selectOption(String(members.find((v: { username: string }) => v.username === name).id))
    await panel.getByRole("checkbox", { name: row.number }).check()
    await panel.getByLabel("交接说明").fill(note)
    await button(panel, "确认移交").click()
    await expect(p.getByRole("status").filter({ hasText: "接收人可" })).toBeVisible()
    await resume(next, note)
    await expect(dialog(next)).toContainText(row.number)
    await expect(dialog(next)).not.toContainText("不转交的备忘")
  } finally {
    await next.close()
  }
})

test("Phone dictation only fills text and a camera document is checked before review", async ({
  page: p,
  browser,
  add,
}) => {
  test.setTimeout(100000)
  const row = await job(add)
  await p.setViewportSize({ width: 375, height: 812 })
  const fixture = await browser.newPage({ viewport: { width: 1080, height: 670 } })
  let photo: Buffer
  try {
    await fixture.setContent(
      '<main style="padding:60px;font:36px/1.75 Arial,sans-serif"><h2>PACKING LIST</h2><div>Packages: 48 CTNS</div><div>Gross Weight: 468.25 KG</div><div>Volume: 2.5 CBM</div></main>',
    )
    photo = await fixture.screenshot()
  } finally {
    await fixture.close()
  }
  // Simulate the browser dictation interface only. No microphone or external speech service.
  await p.addInitScript(() => {
    let permission = false
    class Dictation {
      onerror = () => {}
      onend = () => {}
      onresult = (r: unknown) => void r
      start() {
        if (!permission) {
          permission = true
          this.onerror()
        } else this.onresult({ results: [[{ transcript: "帮我检查装箱单" }]] })
        this.onend()
      }
      stop() {
        this.onend()
      }
      abort() {
        this.onend()
      }
    }
    Object.defineProperty(window, "SpeechRecognition", { value: Dictation, configurable: true })
  })
  const sent: string[] = []
  p.on("request", (req) => {
    if (req.url().endsWith("/api/assist/")) sent.push(req.url())
  })
  await p.goto("/shipments/" + row.id)
  await button(p, "打开助手").click()
  const panel = p.getByRole("dialog", { name: "港序助手" })
  await button(panel, "语音输入").click()
  await button(panel, "开始听写").click()
  await expect(panel).toContainText("无法使用语音")
  await button(panel, "继续打字").click()
  await panel.getByLabel("业务问题").fill("这票")
  await button(panel, "语音输入").click()
  await button(panel, "开始听写").click()
  await expect(panel.getByLabel("业务问题")).toHaveValue("这票 帮我检查装箱单")
  expect(sent).toEqual([])
  await button(panel, "拍照采集单证").click()
  const modal = p.locator("dialog[open]")
  await expect(field(modal, "file")).toHaveAttribute("capture", "environment")
  await button(modal, "改用已有文件").click()
  await expect(field(modal, "file")).not.toHaveAttribute("capture", "environment")
  await button(modal, "用相机拍照").click()
  await field(modal, "file").setInputFiles({ name: "flight.png", mimeType: "image/png", buffer: photo })
  await button(modal, "保存").click()
  await expect(p).toHaveURL(/\/documents\/\d+$/)
  const path = new URL(p.url()).pathname
  await button(panel, "证据").click()
  await expect(panel.locator(".pf-file")).toContainText("flight.png")
  await button(panel, "查看原件").click()
  await expect(panel.locator(".pf-file img")).toBeVisible()
  await fit(p)
  await snapshot(p, "phone-source")
  await button(panel, "关闭").click()
  await expect(panel).not.toBeVisible()
  const record = await currentRecord(p, path)
  expect(record.reviewed_by).toBeFalsy()
  const session = await (await p.request.get("/api/session/")).json()
  const available = session.workspaces.find((w: { name: string }) => w.name === "澜桥物流验收").vision
  if (process.env.PORTFOLD_REQUIRE_OCR === "1") expect(available).toBe(true)
  if (available) {
    await button(p, "本机识别文字").click()
    await expect(button(p, "将建议填入表单")).toBeVisible({ timeout: 50000 })
    await expect(field(p, "weight")).toHaveValue("")
    await button(p, "将建议填入表单").click()
    await expect(field(p, "weight")).toHaveValue("468.25")
    await expect(field(p, "packages")).toHaveValue("48")
  } else {
    await field(p, "weight").fill("468.25")
    await field(p, "packages").fill("48")
  }
  await field(p, "note").fill("按托运人提供的装箱单核对")
  await button(p, "确认复核").click()
  await expect(p).toHaveURL(new RegExp("/shipments/" + row.id))
  const checked = await currentRecord(p, path)
  expect(checked.fields.packages).toBe("48")
  expect(checked.reviewed_by).toBeTruthy()
  if (available) expect(checked.scan_review.sources).toHaveLength(1)
})

test("Escape respects the foreground form, full task and page even after focus moves", async ({
  page: p,
  add,
}) => {
  const j = await job(add)
  await p.goto("/shipments/" + j.id)
  await p.setViewportSize({ width: 375, height: 800 })
  await button(p, "打开助手").click()
  const pane = p.locator(".pf-side")
  await button(pane, "全屏办理").click()
  await p.keyboard.press("Escape")
  await expect(button(pane, "全屏办理")).toBeVisible()
  await button(pane, "拍照采集单证").click()
  await expect(p.locator("dialog[open]")).toHaveCount(1)
  await p.keyboard.press("Escape")
  await expect(p.locator("dialog[open]")).toHaveCount(0)
  await expect(pane).toBeVisible()
  await p.keyboard.press("Escape")
  await expect(pane).not.toBeVisible()
})

test("Trace a shipment from the assistant, resume its verified file on a phone, and scope amounts by role", async ({
  page: p,
  browser,
  add,
}) => {
  const row = await job(add)
  const path = "/shipments/" + row.id
  const title = "查验装箱凭据 " + row.identity
  const ref = "PKG-" + row.identity
  await add("documents", {
    shipment: row.id,
    kind: "invoice",
    filename: "commercial-invoice",
    text: "Invoice 2026 " + row.identity,
  })
  const doc = await add("documents", {
    shipment: row.id,
    kind: "packing",
    filename: "装箱单-" + row.identity,
    text: "Packing list · " + ref + "\nPVG → LAX\n12 CTNS · 468.25 KG\n变频控制器",
  })
  await add("charges", {
    shipment: row.id,
    party: "机场货站",
    direction: "AP",
    item: "货站操作费",
    currency: "USD",
    amount: "1024.53",
  })
  await p.goto(path)
  await button(p, "打开助手").click()
  const result = await ask(p, "回查本票原件")
  expect(result.interaction.view.filters).toEqual({ tab: "proof", files: "1" })
  const pane = p.getByRole("region", { name: "本票业务凭据" })
  const second = pane.locator(".jp-options button").filter({ hasText: doc.number })
  await second.click()
  await expect(pane.locator(".pf-trail")).toContainText(doc.number)
  await button(pane, "查看原件").click()
  await expect(pane.locator("pre")).toContainText(ref)
  await expect(pane.locator(".pf-digest")).toContainText("原件指纹核验通过")
  await fit(p)
  await button(dialog(p), "办理").click()
  await dialog(p).getByLabel("任务名称", { exact: true }).fill(title)
  await button(dialog(p), "保存进度").click()
  await expect(dialog(p).locator(".pf-head")).toContainText(title)
  await button(dialog(p), "收起助手").click()
  await pane.evaluate((e) => e.scrollIntoView({ block: "start" }))
  await snapshot(p, "job-proof")
  const saved = await currentRecord(p, "/threads/" + result.work.uid)
  expect(saved.view.evidence[0]).toMatchObject({ kind: "documents", id: doc.id })
  expect(
    saved.references.some(
      (r: { kind: string; id: number }) => r.kind === "documents" && r.id === doc.id,
    ),
  ).toBeTruthy()
  const mobile = await phone(browser)
  try {
    await resume(mobile, title)
    await button(dialog(mobile), "关闭").click()
    const proof = mobile.getByRole("region", { name: "本票业务凭据" })
    await expect(proof.locator(".pf-trail")).toContainText(doc.number)
    await expect(proof.locator(".jp-list")).not.toBeVisible()
    await button(proof, "查看原件").click()
    await expect(proof.locator("pre")).toContainText(ref)
    await proof.evaluate((e) => e.scrollIntoView({ block: "start" }))
    await fit(mobile)
    await snapshot(mobile, "job-proof-phone")
    await button(proof, "返回清单").click()
    await expect(proof.locator(".jp-options button").filter({ hasText: doc.number })).toBeFocused()
    await proof.getByRole("button", { name: /仅含原件/ }).click()
    await proof.getByRole("button", { name: /费用与账单/ }).click()
    await expect(proof.locator(".jp-options")).toContainText("USD 1,024.53")
    await proof.locator(".jp-options button").filter({ hasText: "货站操作费" }).click()
    await expect(proof.locator(".pf-trail")).toContainText("1024.53")
    await fit(mobile)
  } finally {
    await mobile.close()
  }
  const ops = await colleague(browser, add, "ops")
  try {
    await ops.goto(path + "?tab=results")
    await ops.getByRole("link", { name: "回查本票凭据" }).click()
    const proof = ops.getByRole("region", { name: "本票业务凭据" })
    await expect(proof).toContainText(doc.number)
    await expect(proof).not.toContainText("费用与账单")
    await expect(proof).not.toContainText("1,024.53")
  } finally {
    await ops.close()
  }
})

test("Phone verifies the currency and remainder before applying a partial receipt", async ({
  page: p,
  browser,
  add,
}) => {
  const row = await job(add)
  const ref = "B-" + row.identity
  const office = "浦东测试分理处 " + row.identity
  const charge = await add("charges", {
    shipment: row.id,
    party: office,
    direction: "AR",
    item: "机场货站服务",
    currency: "KWD",
    amount: "1245.127",
  })
  await add(
    "charges/" + charge.id + "/invoice",
    { invoice: "T-" + row.identity, issue_on: day(), due_on: day(15) },
    charge.version,
  )
  const path = "/charges/" + charge.id
  await p.goto(path)
  await button(p, "打开助手").click()
  const panel = dialog(p)
  await button(panel, "办理").click()
  await panel.getByLabel("任务名称", { exact: true }).fill(ref)
  await button(panel, "保存进度").click()
  await expect(panel.locator(".pf-head")).toContainText(ref)
  await panel.getByLabel("准备业务操作").selectOption("charges.pay")
  await field(panel, "amount").fill("1100.113")
  await field(panel, "paid_on").fill(day())
  await field(panel, "reference").fill(ref)
  await button(panel, "预览影响").click()
  await expect(panel.locator(".pf-statement")).toContainText("KWD 145.014")
  expect((await currentRecord(p, path)).outstanding).toBe("1245.127")
  const mobile = await phone(browser)
  try {
    await resume(mobile, ref)
    const sheet = dialog(mobile)
    await button(sheet, "全屏办理").click()
    const impact = sheet.locator(".pf-statement")
    for (const value of [office, "应收", row.number, "KWD 1,245.127", "KWD 1,100.113", "KWD 145.014"])
      await expect(impact).toContainText(value)
    await impact.evaluate((el) => el.scrollIntoView({ block: "center" }))
    await fit(mobile)
    await snapshot(mobile, "phone-amount")
    await button(sheet, "确认执行").click()
    await expect(sheet).toContainText("已执行")
    const after = await currentRecord(p, path)
    expect(after.outstanding).toBe("145.014")
    expect(after.payments.filter((v: { reference: string }) => v.reference === ref)).toHaveLength(1)
  } finally {
    await mobile.close()
  }
})

test("The selected shipment can start work and changed evidence blocks phone confirmation", async ({
  page: p,
  browser,
  add,
}) => {
  const row = await job(add)
  await p.goto("/shipments?q=" + row.number)
  await button(p, "打开助手").click()
  await p.getByRole("checkbox", { name: "选中 " + row.number }).check()
  const panel = dialog(p)
  await button(panel, "起草跟进任务").click()
  await expect(field(panel, "title")).toHaveValue("核对运输节点与单证")
  const title = "变动复核 " + row.identity
  await panel.getByLabel("任务名称", { exact: true }).first().fill(title)
  await button(panel, "预览影响").click()
  await expect(panel.locator(".pf-preview")).toContainText(row.number)
  const profile = await (await p.request.get("/api/session/")).json()
  const result = await p.request.patch("/api/shipments/" + row.id + "/", {
    headers: {
      "X-CSRFToken": profile.csrf,
      "X-Workspace": String(
        profile.workspaces.find((s: { name: string }) => s.name === "澜桥物流验收").id,
      ),
      "If-Match": String(row.version),
    },
    data: { reference: "REVISED-" + row.identity },
  })
  expect(result.ok()).toBeTruthy()
  const m = await phone(browser)
  try {
    await resume(m, title)
    const sheet = dialog(m)
    await button(sheet, "全屏办理").click()
    await expect(sheet.locator(".pf-preview")).toContainText("预览依据已变化")
    await expect(button(sheet, "确认执行")).toBeDisabled()
    await button(sheet, "撤回").click()
    await sheet.getByLabel("撤回理由").fill("核对最新客户参考号")
    await button(sheet, "确认撤回").click()
    await expect(button(sheet, "预览影响")).toBeVisible()
  } finally {
    await m.close()
  }
})

test("A stated EUR receipt stays a draft through a human edit and a phone verifies its balance", async ({
  page: p,
  add,
  browser,
}) => {
  const row = await job(add)
  const ref = "S-" + row.identity
  const charge = await add("charges", {
    shipment: row.id,
    party: "滨海电器 " + row.identity,
    direction: "AR",
    item: "目的地操作",
    currency: "EUR",
    amount: "685.45",
  })
  const path = "/charges/" + charge.id
  await add(
    "charges/" + charge.id + "/invoice",
    { invoice: "C-" + ref, issue_on: day(), due_on: day(9) },
    charge.version,
  )
  await p.goto(path)
  await button(p, "打开助手").click()
  const panel = dialog(p)
  const data = await ask(p, "登记收款 EUR 301.40，今天，银行流水号 " + ref)
  expect(data.interaction.draft.action).toBe("charges.pay")
  await expect(field(panel, "amount")).toHaveValue("301.40")
  await expect(field(panel, "paid_on")).toHaveValue(day())
  await expect(field(panel, "reference")).toHaveValue(ref)
  const original = panel.getByLabel("原费用核对")
  await expect(original).toContainText("EUR 685.45")
  await expect(original).toContainText(row.number)
  await expect(original).toContainText("C-" + ref)
  await field(panel, "amount").fill("300.45")
  await field(panel, "amount").scrollIntoViewIfNeeded()
  await snapshot(p, "receipt-edit")
  await button(panel, "预览影响").click()
  await expect(panel.locator(".pf-preview")).toContainText("EUR 385.00")
  expect((await currentRecord(p, path)).outstanding).toBe("685.45")
  const mobile = await phone(browser)
  try {
    await resume(mobile, ref)
    const sheet = dialog(mobile)
    await button(sheet, "全屏办理").click()
    await expect(sheet.locator(".pf-preview")).toContainText("EUR 300.45")
    await expect(sheet.locator(".pf-preview")).toContainText("EUR 385.00")
    await expect(field(sheet, "amount")).toHaveValue("300.45")
    await button(sheet, "确认执行").click()
    await expect(sheet).toContainText("已执行")
    await button(panel, "确认执行").click()
    await expect(panel).toContainText("已执行")
    const after = await currentRecord(p, path)
    expect(after.outstanding).toBe("385.00")
    expect(after.payments.filter((v: { reference: string }) => v.reference === ref)).toHaveLength(1)
    const updated = await currentRecord(p, "/threads/" + data.work.uid)
    expect(updated.turns.filter((e: { kind: string }) => e.kind === "executed")).toHaveLength(1)
    await fit(mobile)
  } finally {
    await mobile.close()
  }
})
