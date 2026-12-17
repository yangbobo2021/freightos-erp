// SPDX-FileCopyrightText: 2026 yangbobo2021
import { test, expect, type Page, type Locator } from "@playwright/test"
import { randomBytes } from "node:crypto"
import { existsSync, readFileSync } from "node:fs"
import { execFileSync } from "node:child_process"
import { day } from "../src/labels"

const company = "澜桥物流验收"
const password = process.env.PORTFOLD_TEST_RUN_PASSWORD!
const contact = "lin.test"
const training = "港序 · 培训空间"
const button = (p: Page | Locator, name: string) => p.getByRole("button", { name, exact: true })
const link = (p: Page | Locator, name: string) => p.getByRole("link", { name, exact: true })
const field = (p: Page | Locator, key: string) => p.locator('[name="' + key + '"]')
const dialog = (p: Page) => p.getByRole("dialog").last()
const save = async (p: Page, name = "保存") => {
  const modal = dialog(p)
  await button(modal, name).click()
  await expect(p.locator("dialog[open]")).toHaveCount(0)
}
const fill = async (p: Page | Locator, values: Record<string, string>) => {
  for (const [k, v] of Object.entries(values)) await field(p, k).fill(v)
}
const login = async (p: Page) => {
  await p.goto("/")
  await fill(p, { username: contact, password })
  await button(p, "登录").click()
  await expect(p.locator(".workspace-button")).toHaveText(company)
}
const switchTo = async (p: Page, name: string) => {
  await p.locator(".workspace-button").click()
  await button(p.locator(".popover"), name).click()
  await expect(p.locator(".workspace-button")).toHaveText(name)
}
const stage = async (p: Page, name: string, state: string) => {
  await button(p, name).click()
  await fill(dialog(p), { evidence: name + " · EV-20" })
  await save(p, "确认")
  await expect(p.locator("h1 .badge")).toHaveText(state)
}
const noOverflow = async (p: Page) => {
  await expect
    .poll(() => p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
    .toBeLessThanOrEqual(1)
}
const errors: string[] = []
test.beforeEach(async ({ page }) => {
  errors.length = 0
  page.on("pageerror", (e) => errors.push(e.message))
  page.on("response", (r) => {
    if (r.status() >= 500) errors.push(r.url() + " " + r.status())
  })
})
test.afterEach(() => {
  expect(errors).toEqual([])
})
test.describe.configure({ mode: "serial" })

test("initialize once, inspect training routes, trace discrepancies and switch languages", async ({
  page: p,
}) => {
  await p.goto("/")
  await fill(p, { company, name: "林远", username: contact, password })
  await button(p, "创建并进入").click()
  await expect(p.locator(".workspace-button")).toHaveText(training)
  await expect(p.locator(".metric").first().locator("strong")).toHaveText("34")
  await expect(p.locator(".map-view path.hit-route").first()).toBeAttached()
  await button(p, "业务助手").click()
  const start = p.viewportSize()!
  for (const width of [1536, 1281, 1024, 375]) {
    await p.setViewportSize({ width, height: 840 })
    await noOverflow(p)
    const amount = p.locator(".metrics .metric.violet strong")
    await expect(amount).toBeVisible()
    await expect
      .poll(() =>
        amount.evaluate((e) => {
          const text = document.createRange()
          text.selectNodeContents(e)
          return text.getClientRects().length === 1 && e.scrollWidth <= e.clientWidth + 1
        }),
      )
      .toBe(true)
  }
  await p.setViewportSize(start)
  await button(p, "今天优先处理什么？").click()
  const chat = dialog(p)
  await expect(chat.locator(".answer").last()).toContainText("今天你有 12 项待办")
  await chat.getByLabel("业务问题").fill("工作概览")
  await button(chat, "提问").click()
  await expect(chat.locator(".answer").last()).toContainText("34 票活跃业务")
  await p.keyboard.press("Escape")
  await p.locator("a.attention").filter({ hasText: "单证数据不一致" }).click()
  await expect(p.locator(".issue-table")).toContainText("1228")
  await expect(p.locator(".issue-table")).toContainText("1300")
  await p.locator(".lang").click()
  await expect(p.locator(".issue-table")).toContainText("Packages")
  await expect(p).toHaveURL(/shipments\/\d+\?tab=documents/)
  await p.locator(".lang").click()
  await button(p, "分析此票").click()
  await button(p, "草拟客户进度邮件").click()
  await expect(dialog(p).locator(".answer")).toContainText("运输进度更新")
  await expect(dialog(p).locator(".answer")).not.toContainText("毛利")
  await p.keyboard.press("Escape")
  await switchTo(p, company)
  await expect(p.locator(".metric").first().locator("strong")).toHaveText("0")
  await expect(p.locator(".first-job")).toContainText("开始第一票业务")
  await expect(p.locator(".first-job")).toContainText("0 / 3")
  await p.reload()
  await expect(p.locator(".workspace-button")).toHaveText(company)
  await expect(p.locator(".account")).toHaveCount(0)
})

test("reconcile personal work and reminders across the assistant, action center and phone", async ({
  page: p,
}) => {
  await login(p)
  await switchTo(p, training)
  await button(p, "打开助手").click()
  const chat = dialog(p)
  const current = chat.locator(".answer").last()
  const items = current.locator(".pf-worklist li")
  const heading = current.locator(".pf-worklist-top")
  await chat.getByLabel("业务问题").fill("今天有哪些任务需要我跟踪处理？")
  await button(chat, "提问").click()
  await expect(current).toContainText("5 项已逾期，7 项今天到期")
  await expect(current).toContainText("4 项跟进任务和 8 项业务提醒")
  await expect(items).toHaveCount(12)
  await expect(items.first()).toContainText("核对装箱单件数")
  await expect(current.locator(".pf-due-late")).toHaveCount(5)
  await expect(current.locator(".pf-due-today")).toHaveCount(7)
  await expect(current).not.toContainText("确认目的港代理费用")
  const numbers = (await current.locator(".pf-item-ref").allTextContents()).map((s) => s.split(" · ")[1])
  await link(heading, "查看全部 12 项").click()
  await expect(chat).toBeVisible()
  await expect(p).toHaveURL(/decisions\?scope=mine&window=due$/)
  await expect(p.getByLabel("时限", { exact: true })).toHaveValue("due")
  await expect(p.locator(".agenda-row")).toHaveCount(12)
  for (const [i, n] of numbers.entries()) await expect(p.locator(".agenda-row").nth(i)).toContainText(n)
  await noOverflow(p)
  await button(chat, "只看已逾期的").click()
  await expect(items).toHaveCount(5)
  await button(chat, "只看跟进任务").click()
  await expect(items).toHaveCount(2)
  await p.setViewportSize({ width: 375, height: 812 })
  await button(chat, "全屏办理").click()
  await button(chat, "只看今天到期的").click()
  await expect(current).toContainText("补录报关放行凭证")
  await expect(items).toHaveCount(2)
  await noOverflow(p)
  await link(heading, "查看全部 2 项").click()
  await expect(chat).toBeHidden()
  await expect(p.getByLabel("事项类型")).toHaveValue("task")
  await expect(p.getByLabel("时限", { exact: true })).toHaveValue("today")
  await expect(p.locator(".agenda-row")).toHaveCount(2)
  await noOverflow(p)
  await button(p, "打开助手").click()
  await expect(items.first()).toContainText("跟进收货人到港安排")
  const source = await items.first().locator("a").getAttribute("href")
  expect(source).toMatch(/^\/tasks\/\d+$/)
  // Pause a cold page load until the user has opened the office picker.
  // A warm JS cache may leave only the task request to hold.
  let release!: () => void
  const pending = new Promise<void>((resolve) => {
    release = resolve
  })
  const delayed = (url: URL) =>
    (url.pathname.startsWith("/assets/") && url.pathname.endsWith(".js")) ||
    url.pathname === "/api" + source + "/"
  await p.route(delayed, async (route) => {
    await pending
    await route.continue()
  })
  const office = button(p.locator("#office-options"), company)
  try {
    await items.first().locator("a").click()
    await expect(p).toHaveURL(source!)
    await expect(chat).toBeHidden()
    await expect(p.locator(".agenda-row")).toHaveCount(0)
    await expect(p.locator("main .status-box")).toBeVisible()
    await noOverflow(p)
    await p.setViewportSize({ width: 1440, height: 960 })
    await p.locator(".workspace-button").click()
    await expect(office).toBeVisible()
  } finally {
    release()
  }
  await expect(p.locator("main h1")).toContainText("跟进收货人到港安排")
  await expect(office).toBeVisible()
  await office.click()
  await expect(p.locator(".workspace-button")).toHaveText(company)
})

test("route an incoming message through a rate, review, client copy and conversion", async ({
  page: p,
}, info) => {
  await login(p)
  await link(p, "运价中心").click()
  await button(p, "新建运价").click()
  await fill(dialog(p), {
    origin: "CNSHA",
    destination: "NLRTM",
    carrier: "Port Test Ocean",
    transit_days: "30",
    buy: "1251.30",
    sell: "1620.50",
  })
  await save(p)
  await expect(p.locator("h1")).toContainText("启用中")
  await link(p, "流程规则").click()
  await button(p, "新建规则").click()
  await fill(dialog(p), { title: "安排码头提柜" })
  await save(p)
  await link(p, "委托收件箱").click()
  await button(p, "导入委托").click()
  await fill(dialog(p), {
    subject: "本月一票出口委托",
    sender: "ops@example.org",
    body: [
      "POL: Shanghai",
      "POD: Rotterdam",
      "1 x 40HQ FOB",
      "Commodity: Lamps",
      "Packages: 42",
      "Gross weight: 1234.50 KG",
      "Volume: 36 CBM",
      "Ready: " + day(),
    ].join("\n"),
  })
  await save(p)
  await expect(field(p, "origin")).toHaveValue("CNSHA")
  await expect(field(p, "destination")).toHaveValue("NLRTM")
  await expect(field(p, "packages")).toHaveValue("42")
  await button(p, "新客户").click()
  await fill(dialog(p), { name: "青枫灯具", contact: "林先生", email: "ops@example.org" })
  await save(p)
  await expect(button(p, "客户")).toContainText("青枫灯具")
  await button(p, "确认复核").click()
  await expect(button(p, "创建报价")).toBeEnabled()
  await button(p, "创建报价").click()
  await expect(field(dialog(p), "goods")).toHaveValue("Lamps")
  await dialog(p).locator(".rate-list button").filter({ hasText: "Port Test Ocean" }).click()
  await expect(field(dialog(p), "buy")).toHaveValue("1251.30")
  await fill(dialog(p), { notes: "INTERNAL-ONLY" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("待审批")
  await button(p, "批准报价").click()
  await fill(dialog(p), { note: "REVIEW-PRIVATE" })
  await save(p, "确认")
  await expect(p.locator("h1 .badge")).toHaveText("已批准")
  await expect(p.locator(".prose")).toContainText("1,620.50")
  await p.getByLabel("打印语言").selectOption("en")
  await expect(p.locator(".sheet")).toContainText("Ocean freight quotation")
  await expect(p.locator(".sheet")).toContainText("青枫灯具")
  const file = info.outputPath("client-copy.pdf")
  await p.pdf({ path: file, format: "A4", printBackground: true })
  const printed = execFileSync(
    "../.venv/bin/python",
    [
      "-c",
      "import sys, pypdf; print(' '.join(p.extract_text() for p in pypdf.PdfReader(sys.argv[1]).pages))",
      file,
    ],
    { encoding: "utf-8" },
  )
  expect(printed).toContain("Ocean freight quotation")
  expect(printed).toContain("1,620.50")
  expect(printed).not.toMatch(/INTERNAL-ONLY|REVIEW-PRIVATE|1,251|369\.20/)
  await button(p, "确认成交并转单").click()
  await fill(dialog(p), { evidence: "PO-601" })
  await save(p, "确认")
  await expect(p.locator("h1 .badge")).toHaveText("待订舱")
  await p.reload()
  await expect(p.locator("h1 .badge")).toHaveText("待订舱")
  await button(p, "费用").click()
  await expect(p.locator("table").first()).toContainText("369.20")
  await expect(p.locator(".card").filter({ hasText: "费用结算" }).locator("tbody tr")).toHaveCount(2)
})

const jobFromHome = async (p: Page) => {
  await p.locator(".latest tbody a").first().click()
  await expect(p.locator(".job-head")).toBeVisible()
}
test("record a booking, load a box, review source files, advance events and gate closing", async ({
  page: p,
}) => {
  await login(p)
  await expect(p.locator(".first-job")).toHaveCount(0)
  await jobFromHome(p)
  await button(p, "确认订舱").click()
  await fill(dialog(p), { evidence: "Missing booking" })
  await button(dialog(p), "确认").click()
  await expect(dialog(p).getByRole("alert")).toContainText("关联集运")
  await button(dialog(p), "取消").click()
  await button(p, "新建集运").click()
  await fill(dialog(p), {
    carrier: "Port Test Ocean",
    mbl: "MBL-TEST",
    vessel: "PORT TEST",
    voyage: "018W",
    etd: day(),
    eta: day(30),
    cutoff: day(-2),
  })
  await button(dialog(p), "保存").click()
  await expect(dialog(p).getByText("编辑单票")).toBeVisible()
  await expect(button(dialog(p), "关联集运")).toContainText("PORT TEST")
  await expect(field(dialog(p), "packages")).toHaveValue("42")
  await expect(field(dialog(p), "weight")).toHaveValue("1234.500")
  await expect(field(dialog(p), "incoterm")).toHaveValue("FOB")
  await fill(dialog(p), {
    booking: "BK-001",
    hbl: "HB-01",
    packages: "42",
    weight: "1234.5",
    volume: "36",
    consignee: "North Lamp Co.",
  })
  await save(p)
  await expect(p.locator(".card").getByText("BK-001", { exact: true })).toBeVisible()
  await p.getByLabel("打印语言").selectOption("en")
  await expect(p.locator(".sheet")).toContainText("Shipping instructions · For review")
  await expect(p.locator(".sheet")).toContainText("North Lamp Co.")
  await expect(p.locator(".sheet")).not.toContainText("1,251.30")
  await expect(p.locator("html")).toHaveAttribute("lang", "zh-CN")
  await stage(p, "确认订舱", "已订舱")
  await p.locator(".job-tabs button").filter({ hasText: "待办" }).click()
  await link(p, "安排码头提柜").click()
  await button(p, "完成任务").click()
  await fill(dialog(p), { resolution: "已通知堆场" })
  await save(p, "确认")
  await expect(p.locator("h1")).toContainText("已完成")
  await p.locator(".details a[href*='/shipments/']").click()
  await p.locator(".job-tabs button").filter({ hasText: "货柜" }).click()
  await button(p, "新增货柜").click()
  await fill(dialog(p), { code: "PFDU2000020", seal: "SEAL-01" })
  await save(p)
  await expect(link(p, "PFDU2000020")).toBeVisible()
  await stage(p, "登记装箱", "已装箱")
  await p.locator(".job-tabs button").filter({ hasText: "单证" }).click()
  await button(p, "上传单证").click()
  const source = Buffer.from("Packages: 24\nGross weight: 1234.50 KG\nVolume: 36 CBM")
  await field(dialog(p), "file").setInputFiles({
    name: "packing.txt",
    mimeType: "text/plain",
    buffer: source,
  })
  await save(p)
  await expect(p.locator(".issue-row")).toContainText("24")
  await link(p, "packing.txt").click()
  const downloading = p.waitForEvent("download")
  await button(p, "下载原件").click()
  const downloaded = await downloading
  expect(readFileSync(await downloaded.path())).toEqual(source)
  await fill(p, { packages: "42", note: "订正录入，依据委托方确认" })
  await button(p, "确认复核").click()
  await expect(p.locator(".job-tabs")).toBeVisible()
  await expect(p.locator(".issue-row")).toHaveCount(0)
  await expect(p.getByRole("table")).toContainText("已复核")
  if (process.platform === "darwin" && existsSync("../.local/portfold-reader")) {
    const canvas = await p
      .context()
      .browser()!
      .newPage({ viewport: { width: 1000, height: 560 } })
    await canvas.setContent(
      '<main style="padding:64px;font:32px/1.7 Helvetica"><h2>PACKING LIST</h2><div>Packages: 42 CTNS</div><div>Gross Weight: 1,234.50 KG</div><div>Volume: 36 CBM</div></main>',
    )
    const buffer = await canvas.screenshot()
    await canvas.close()
    await button(p, "上传单证").click()
    await field(dialog(p), "file").setInputFiles({ name: "original.png", mimeType: "image/png", buffer })
    await save(p)
    await link(p, "original.png").click()
    await button(p, "本机识别文字").click()
    await expect(p.locator(".suggestions")).toContainText("1234.50", { timeout: 30000 })
    await expect(field(p, "weight")).toHaveValue("")
    await button(p, "将建议填入表单").click()
    await expect(field(p, "packages")).toHaveValue("42")
    await expect(field(p, "weight")).toHaveValue("1234.50")
    await button(p, "确认复核").click()
    await expect(p.getByRole("table").locator("tbody tr").filter({ hasText: "已复核" })).toHaveCount(2)
  }
  await stage(p, "登记放行", "已放行")
  await stage(p, "确认开船", "运输中")
  await stage(p, "确认到港", "已到港")
  await stage(p, "登记签收", "已签收")
  await button(p, "结案").click()
  await fill(dialog(p), { evidence: "Check gate" })
  await button(dialog(p), "确认").click()
  await expect(dialog(p).getByRole("alert")).toContainText("未核销")
  await button(dialog(p), "取消").click()
  await p.locator(".job-tabs button").filter({ hasText: "货柜" }).click()
  await link(p, "PFDU2000020").click()
  await button(p, "释放货柜").click()
  await fill(dialog(p), { reason: "EIR-0007" })
  await save(p, "确认")
  await expect(p.locator("h1 .badge")).toHaveText("已释放")
  // Later cases share this office. Retire the rule after testing its task and resolution.
  await link(p, "流程规则").click()
  await link(p, "安排码头提柜").click()
  await button(p, "编辑").click()
  await field(dialog(p), "active").uncheck()
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已停用")
})

test("apply partial receipts, reverse with evidence, settle, close, filter and export", async ({
  page: p,
}) => {
  await login(p)
  await link(p, "费用结算").click()
  for (const ar of [true, false]) {
    const side = ar ? "应收" : "应付",
      action = ar ? "登记收款" : "登记付款"
    await p.locator("tbody tr").filter({ hasText: side }).getByRole("link").click()
    await button(p, "登记账单").click()
    await fill(dialog(p), { invoice: ar ? "AR-411" : "AP-422", due_on: day(7) })
    await save(p, "确认")
    if (ar) {
      await button(p, action).click()
      await fill(dialog(p), { amount: "200.50", reference: "RECEIVED-PART" })
      await save(p, "确认")
      await expect(p.locator(".figures")).toContainText("1,420.00")
      await button(p, "冲销").click()
      await fill(dialog(p), { reason: "付款人核对后冲销" })
      await save(p, "确认")
      await expect(p.getByRole("table")).toContainText("付款人核对后冲销")
      await expect(p.locator(".figures")).toContainText("1,620.50")
    }
    await button(p, action).click()
    await fill(dialog(p), { reference: ar ? "RECEIVED-FULL" : "PAID-FULL" })
    await save(p, "确认")
    await expect(p.locator("h1 .badge")).toHaveText("已结清")
    await p.getByLabel("打印语言").selectOption("en")
    await expect(p.locator(".sheet")).toContainText("Outstanding")
    await expect(p.locator(".sheet")).toContainText(ar ? "AR-411" : "AP-422")
    await expect(p.locator(".sheet")).not.toContainText("RECEIVED-PART")
    await link(p, "费用结算").click()
  }
  await p.getByLabel("收付", { exact: true }).selectOption("AR")
  await expect(p.locator(".records tbody tr")).toHaveCount(1)
  const downloading = p.waitForEvent("download")
  await button(p, "导出 CSV").click()
  const csv = readFileSync(await (await downloading).path(), "utf8")
  expect(csv).toContain("青枫灯具")
  expect(csv).not.toContain("Port Test Ocean")
  await link(p, "运营总览").click()
  await jobFromHome(p)
  await stage(p, "结案", "已结案")
  await expect(button(p, "编辑")).toHaveCount(0)
  await p.locator(".log-box summary").click()
  await expect(p.locator(".log-box")).toContainText("advance")
  await p.reload()
  await expect(p.locator("h1 .badge")).toHaveText("已结案")
})

test("admit a read-only colleague and deactivate their membership", async ({ page: p, browser }) => {
  await login(p)
  await link(p, "空间设置").click()
  await button(p, "邀请成员").click()
  await expect(dialog(p)).toContainText("操作和只读岗位")
  await button(dialog(p), "生成邀请链接").click()
  const url = await dialog(p).getByLabel("邀请链接").inputValue()
  await button(dialog(p), "完成").click()
  const other = await browser.newPage()
  try {
    await other.goto(url)
    await fill(other, {
      username: "other.qa",
      name: "只读同事",
      password: randomBytes(15).toString("hex"),
    })
    await button(other, "接受邀请").click()
    await expect(other.locator(".workspace-button")).toHaveText(company)
    await expect(button(other, "新建单票")).toHaveCount(0)
    await expect(link(other, "运价中心")).toHaveCount(0)
    await expect(link(other, "费用结算")).toHaveCount(0)
    await expect(other.locator(".metrics")).toContainText("待复核单证")
    await expect(other.locator(".metrics")).not.toContainText("毛利")
    await button(other, "业务助手").click()
    await expect(dialog(other)).not.toContainText("运价对比")
    await other.keyboard.press("Escape")
    await link(other, "客户管理").click()
    await expect(link(other, "青枫灯具")).toBeVisible()
    await expect(button(other, "新建客户")).toHaveCount(0)
    await p.reload()
    await button(p, "调整权限").click()
    await field(dialog(p), "active").uncheck()
    await save(p)
    await expect(p.locator("tbody")).toContainText("已停用")
    await other.reload()
    await expect(other.getByText("当前账号暂无可访问的工作空间。")).toBeVisible()
  } finally {
    await other.close()
  }
})
test("fit narrow screens and provide mobile access to records and navigation", async ({ page: p }) => {
  await p.setViewportSize({ width: 375, height: 812 })
  await login(p)
  await noOverflow(p)
  await switchTo(p, training)
  await expect(p.locator(".map-view")).toBeVisible()
  await noOverflow(p)
  await button(p, "打开菜单").click()
  await link(p, "单票业务").click()
  await expect(p.locator(".records tbody tr")).toHaveCount(30)
  await noOverflow(p)
  await p.locator(".records tbody a").first().click()
  await expect(p.locator(".job-tabs")).toBeVisible()
  await noOverflow(p)
  await button(p, "分析此票").click()
  await expect(dialog(p)).toBeVisible()
  await noOverflow(p)
  await p.keyboard.press("Escape")
  await button(p, "打开菜单").click()
  await link(p, "经营分析").click()
  await expect(p.locator(".trend")).toBeVisible()
  await noOverflow(p)
})

test("inspect an EML, choose conflicting evidence and match its customer", async ({ page: p }) => {
  await login(p)
  await p.goto("/inbox")
  await button(p, "导入委托").click()
  await button(p, "导入 .eml").click()
  const original = Buffer.from(
    [
      "From: ops@example.org",
      "Subject: Shanghai to Rotterdam",
      "MIME-Version: 1.0",
      'Content-Type: multipart/mixed; boundary="test-boundary"',
      "",
      "--test-boundary",
      "Content-Type: text/plain; charset=utf-8",
      "",
      "1 x 40HQ FOB",
      "Packages: 100",
      "--test-boundary",
      "Content-Type: text/plain",
      'Content-Disposition: attachment; filename="packing.txt"',
      "",
      "Packages: 110",
      "Gross Weight: 1440 KG",
      "--test-boundary--",
      "",
    ].join("\r\n"),
  )
  await field(dialog(p), "file").setInputFiles({
    name: "ocean.eml",
    mimeType: "message/rfc822",
    buffer: original,
  })
  await save(p)
  const downloading = p.waitForEvent("download")
  await button(p.locator(".heading"), "下载原件").click()
  expect(readFileSync(await (await downloading).path())).toEqual(original)
  await p.locator(".suggestions button").filter({ hasText: "青枫灯具" }).click()
  await button(p, "确认复核").click()
  await expect(p.getByRole("alert")).toContainText("逐项核实")
  const candidates = p.locator(".review-conflicts")
  await expect(candidates.getByRole("button", { name: /^正文 · 100\s*第 2 行$/ })).toBeVisible()
  await candidates.getByRole("button", { name: /^packing\.txt · 110\s*第 1 行$/ }).click()
  await expect(field(p, "packages")).toHaveValue("110")
  await button(p, "确认复核").click()
  await expect(button(p, "创建报价")).toBeEnabled()
  await p.reload()
  await expect(field(p, "packages")).toHaveValue("110")
  await expect(button(p, "客户")).toContainText("青枫灯具")
})

test("turn a discrepancy into one reviewed follow-up assigned to the shipment", async ({ page: p }) => {
  await login(p)
  await switchTo(p, training)
  await p.locator("a.attention").filter({ hasText: "单证数据不一致" }).click()
  await button(p, "业务概览").click()
  const issue = p.locator(".followup").filter({ hasText: "核对单证差异" })
  await button(issue, "安排跟进").click()
  await expect(field(dialog(p), "notes")).toHaveValue(/1228/)
  await button(dialog(p), "取消").click()
  await button(issue, "安排跟进").click()
  await fill(dialog(p), { title: "回电确认装箱单差额" })
  await save(p)
  await link(issue, "已分派，查看任务").click()
  await expect(p).toHaveURL(/tasks\/\d+$/)
  await expect(p.locator(".heading h1")).toContainText("回电确认装箱单差额")
  await expect(p.locator(".details")).toContainText("单票跟进建议")
})

test("sell additional services in separate currencies without disclosing the supplier or cost-only lines", async ({
  page: p,
}, info) => {
  await login(p)
  await link(p, "客户管理").click()
  await link(p, "青枫灯具").click()
  await button(p, "新建报价").click()
  await fill(dialog(p), { origin: "CNSHA", destination: "NLRTM", quantity: "2" })
  await dialog(p).locator(".rate-list button").filter({ hasText: "Port Test Ocean" }).click()
  await button(p, "加一项费用").click()
  await fill(dialog(p), {
    "fee-0-item": "THC",
    "fee-0-party": "BUYER-PRIVATE-001",
    "fee-0-sell": "224.55",
    "fee-0-buy": "180.11",
  })
  await field(dialog(p), "fee-0-currency").selectOption("CNY")
  await field(dialog(p), "fee-0-basis").selectOption("unit")
  await button(p, "加一项费用").click()
  await fill(dialog(p), {
    "fee-1-item": "PRIVATE-INSPECTION",
    "fee-1-party": "BUYER-PRIVATE-002",
    "fee-1-sell": "0",
    "fee-1-buy": "85.30",
  })
  await field(dialog(p), "fee-1-currency").selectOption("EUR")
  await expect(dialog(p).locator(".price-totals")).toContainText("449.10")
  await save(p)
  await button(p, "批准报价").click()
  await expect(dialog(p).getByRole("alert")).toContainText("低于成本")
  await fill(dialog(p), { note: "AGREED-INTERNAL" })
  await save(p, "确认")
  const letter = p.locator(".prose")
  await expect(letter).toContainText("CNY 449.10")
  await expect(letter).not.toContainText("PRIVATE")
  const file = info.outputPath("multiple-currencies.pdf")
  await p.pdf({ path: file, format: "A4", printBackground: true })
  const printed = execFileSync(
    "../.venv/bin/python",
    [
      "-c",
      "import sys,pypdf;print(' '.join(p.extract_text() for p in pypdf.PdfReader(sys.argv[1]).pages))",
      file,
    ],
    { encoding: "utf-8" },
  )
  expect(printed).toContain("3,241.00")
  expect(printed).toContain("449.10")
  expect(printed).not.toMatch(/PRIVATE|INTERNAL|360\.22|85\.30|EUR/)
})

test("review imported customer rows, fix the file, then commit once", async ({ page: p }) => {
  await login(p)
  await link(p, "客户管理").click()
  await button(p, "批量导入").click()
  const pick = async (csv: string) =>
    field(dialog(p), "file").setInputFiles({
      name: "accounts.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(csv),
    })
  await pick("名称,电子邮箱\n松岭纺织,ops@example.org\n青枫灯具,admin@example.org")
  await button(p, "校验并预览").click()
  await expect(dialog(p).getByRole("alert")).toContainText("未写入任何数据")
  await expect(dialog(p)).toContainText("第 3 行")
  await pick("名称,电子邮箱\n松岭纺织,ops@example.org\n栖石贸易,desk@example.org")
  await button(p, "校验并预览").click()
  await expect(dialog(p)).toContainText("已校验 2 行")
  await save(p, "确认导入 2 条")
  await expect(link(p, "栖石贸易")).toBeVisible()
  await expect(link(p, "松岭纺织")).toBeVisible()
})

test("print one AR statement and reconcile three invoices to one reference", async ({
  page: p,
}, info) => {
  await login(p)
  await switchTo(p, training)
  await link(p, "费用结算").click()
  await link(p, "账龄与对账").click()
  await link(p, "远枝纺织").click()
  await expect(p.locator(".statement tbody tr")).toHaveCount(3)
  await expect(p.locator(".statement")).toContainText("22,671.00")
  const file = info.outputPath("ar-statement.pdf")
  await p.pdf({ path: file, format: "A4", printBackground: true })
  const printed = execFileSync(
    "../.venv/bin/python",
    [
      "-c",
      "import sys,pypdf;print(' '.join(p.extract_text() for p in pypdf.PdfReader(sys.argv[1]).pages))",
      file,
    ],
    { encoding: "utf-8" },
  )
  expect(printed).toContain("22,671.00")
  expect(printed).toContain("IN-AR")
  expect(printed).not.toContain("IN-AP")
  await p.getByLabel("全选", { exact: true }).check()
  await button(p, "合并核销 · 3").click()
  await fill(dialog(p), { reference: "BATCH-987", amount: "1.00" })
  await button(p, "确认核销").click()
  await expect(dialog(p).getByRole("alert")).toContainText("不符")
  await fill(dialog(p), { amount: "22671.00" })
  await save(p, "确认核销")
  await expect(p).toHaveURL(/remittances\/\d+$/)
  await expect(p.locator(".details")).toContainText("BATCH-987")
  await expect(p.locator("tbody tr")).toHaveCount(3)
  await p.reload()
  await expect(p.locator(".details")).toContainText("22,671.00")
  await link(p, "返回列表").click()
  await expect(p.locator("table")).toContainText("BATCH-987")
})

test("fill only missing information from two independently reviewed similar orders", async ({
  page: p,
}) => {
  await login(p)
  for (const batch of ["201", "202", "203"]) {
    await p.goto("/inbox")
    await button(p, "导入委托").click()
    await fill(dialog(p), {
      subject: "季节性灯具委托 第" + batch + "批",
      sender: "desk@example.org",
      body: "每周常规补货，麻烦安排港口提箱并核对最新船期，仍按之前要求备货。批次 " + batch,
    })
    await save(p)
    await expect(button(p, "确认复核")).toBeVisible()
    if (batch !== "203") {
      await p.locator(".suggestions button").filter({ hasText: "栖石贸易" }).click()
      await fill(p, { origin: "CNSHA", destination: "NLRTM", goods: "LED lamp", packages: "47" })
      await button(p, "确认复核").click()
      await expect(button(p, "创建报价")).toBeEnabled()
    }
  }
  const panel = p.locator(".recall-panel")
  await expect(panel).toContainText("相似委托建议")
  await expect(panel.locator(".recall-row").filter({ hasText: "LED lamp" }).locator("a")).toHaveCount(2)
  await expect(field(p, "goods")).toHaveValue("")
  await panel.getByRole("button", { name: /关联客户并补全/ }).click()
  await expect(field(p, "goods")).toHaveValue("LED lamp")
  await expect(field(p, "packages")).toHaveValue("")
  await button(p, "还原").click()
  await expect(field(p, "goods")).toHaveValue("")
  await fill(p, { goods: "Reading lamp" })
  await panel.getByRole("button", { name: /关联客户并补全/ }).click()
  await expect(field(p, "origin")).toHaveValue("CNSHA")
  await expect(field(p, "goods")).toHaveValue("Reading lamp")
  await button(p, "确认复核").click()
  await expect(button(p, "创建报价")).toBeEnabled()
  await p.reload()
  await expect(field(p, "goods")).toHaveValue("Reading lamp")
  await expect(panel).toHaveCount(0)
  await button(p, "创建报价").click()
  await expect(field(dialog(p), "quantity")).toHaveValue("")
  await expect(field(dialog(p), "equipment")).toHaveValue("")
})

test("compare rate alternatives from a Chinese question and prepare a quote without saving", async ({
  page: p,
}) => {
  await login(p)
  await switchTo(p, training)
  await button(p, "业务助手").click()
  await button(p, "上海到汉堡 2 × 40HQ 运价对比").click()
  const choice = dialog(p).locator(".rate-offer").filter({ hasText: "LUMEN" })
  await expect(dialog(p).locator(".rate-offer")).toHaveCount(2)
  await expect(choice).toContainText("最低买价")
  await expect(choice).toContainText("4,180.00")
  await expect(dialog(p)).toContainText("比最低买价快 3 天")
  await button(choice, "带入报价").click()
  await expect(field(dialog(p), "quantity")).toHaveValue("2")
  await expect(field(dialog(p), "carrier")).toHaveValue("LUMEN")
  await expect(field(dialog(p), "buy")).toHaveValue("2090.00")
  await p.keyboard.press("Escape")
  await expect(p.locator("dialog[open]")).toHaveCount(0)
  await expect(p.locator("h1")).toContainText("运营总览")
})

test("preview a carrier revision, confirm, then supersede the pending update and review the latest draft", async ({
  page: p,
}) => {
  await login(p)
  await switchTo(p, training)
  await p.goto("/consols?q=PFML705600")
  await p.locator('a[href^="/consols/"]').first().click()
  for (const delta of [42, 49]) {
    await button(p, "船期变更").click()
    await fill(dialog(p), {
      notice: "MBL: PFML705600\nRevised ETA: " + day(delta) + "\nINTERNAL REMARK",
    })
    await button(p, "预览影响").click()
    await expect(dialog(p).locator(".schedule-diff")).toContainText(day(delta))
    await expect(dialog(p).locator(".schedule-impact details")).toHaveCount(1)
    if (delta === 42) {
      await button(p, "返回核对").click()
      await expect(field(p, "notice")).toHaveValue(/INTERNAL/)
      await button(p, "预览影响").click()
    } else {
      await expect(dialog(p)).toContainText("未完成通知任务将标记为已替代")
    }
    await button(p, "确认改期并创建任务").click()
    await expect(p.locator(".schedule-log details").first()).toContainText(day(delta))
    await expect(p.locator("dialog[open]")).toHaveCount(0)
  }
  await p.locator(".schedule-log details").first().locator("a").first().click()
  await expect(p.locator("h1")).toContainText("确认船期调整")
  await button(p, "English").click()
  await expect(p.locator(".raw-text").first()).toContainText("Schedule update")
  await expect(p.locator(".raw-text").first()).toContainText(day(49))
  await expect(p.locator(".raw-text").first()).not.toContainText("INTERNAL")
  await button(p, "完成任务").click()
  await fill(dialog(p), { resolution: "已电话告知客户并登记结果" })
  await save(p, "确认")
  await expect(p.locator("h1 .badge")).toContainText("已完成")
})

test("create an independent foreign company, register a local terminal and switch back", async ({
  page: p,
}) => {
  await login(p)
  await link(p, "空间设置").click()
  await button(p, "新增公司").click()
  await fill(dialog(p), { name: "Pacific Cargo West", code: "LAX" })
  await field(dialog(p), "country").selectOption("US")
  await expect(field(dialog(p), "base_currency")).toHaveValue("USD")
  await expect(field(dialog(p), "time_zone")).toHaveValue("America/New_York")
  await field(dialog(p), "time_zone").selectOption("America/Los_Angeles")
  await save(p)
  await expect(p.getByRole("row").filter({ hasText: "Pacific Cargo West" })).toBeVisible()
  await switchTo(p, "Pacific Cargo West")
  await expect(p.locator(".first-job")).toContainText("0 / 3")
  await link(p, "空间设置").click()
  await expect(p.locator(".subtitle")).toContainText("America/Los_Angeles")
  await button(p, "新增地点").click()
  await field(dialog(p), "kind").selectOption("depot")
  await fill(dialog(p), {
    code: "USQZX",
    zh: "美国西岸堆场",
    en: "West Yard",
    lon: "-118.33",
    lat: "34.03",
  })
  await save(p)
  await expect(p.getByText(/USQZX · 美国西岸堆场/)).toBeVisible()
  await switchTo(p, company)
  await link(p, "空间设置").click()
  await expect(p.getByText(/USQZX · 美国西岸堆场/)).toHaveCount(0)
})

test("rate an air import by chargeable weight, reconcile cold cargo and clear after arrival", async ({
  page: p,
}) => {
  await login(p)
  await link(p, "客户管理").click()
  await link(p, "青枫灯具").click()
  await button(p, "新建报价").click()
  await field(dialog(p), "mode").selectOption("air")
  await field(dialog(p), "direction").selectOption("import")
  await field(dialog(p), "category").selectOption("cold")
  await expect(field(dialog(p), "basis")).toHaveValue("chargeable")
  await expect(field(dialog(p), "equipment")).toHaveValue("LOOSE")
  await fill(dialog(p), {
    origin: "USJFK",
    destination: "CNPVG",
    goods: "温控样品",
    weight: "180",
    volume: "1.501",
    carrier: "Altitude Air",
    buy: "2.13",
    sell: "2.99",
    minimum_sell: "800",
  })
  await expect(dialog(p)).toContainText("250.5")
  await expect(dialog(p).locator(".price-totals")).toContainText("533.57")
  await save(p)
  await button(p, "批准报价").click()
  await save(p, "确认")
  await expect(p.locator(".prose")).toContainText("最低收费")
  await expect(p.locator(".prose")).toContainText("800.00")
  await button(p, "确认成交并转单").click()
  await fill(dialog(p), { evidence: "Client ACK 165" })
  await save(p, "确认")
  await expect(p.locator("h1 .badge")).toHaveText("待预报")
  await expect(p.locator(".job-head")).toContainText("空运 · 进口")
  await expect(p.locator(".job-tabs")).not.toContainText("货柜")
  await button(p, "新建集运").click()
  await expect(field(dialog(p), "mode")).toHaveValue("air")
  await expect(dialog(p)).toContainText("航空主运单")
  await fill(dialog(p), {
    carrier: "Altitude Air",
    mbl: "999-12345675",
    vessel: "Altitude 7",
    voyage: "ALT220",
    etd: day(-2),
    eta: day(),
  })
  await button(dialog(p), "保存").click()
  await expect(dialog(p).getByText("编辑单票")).toBeVisible()
  // The next action must not capture the previous version, even over a slow refresh.
  await p.route("**/api/shipments/*/", async (route) => {
    if (route.request().method() === "GET") await new Promise((resolve) => setTimeout(resolve, 350))
    await route.continue()
  })
  await fill(dialog(p), { booking: "PRE-19", hbl: "HA-002" })
  await save(p)
  await stage(p, "确认预报", "已预报")
  await p.locator(".job-tabs button").filter({ hasText: "货物明细" }).click()
  await button(p, "新增货物").click()
  await field(dialog(p), "country").selectOption("US")
  await fill(dialog(p), {
    packages: "3",
    weight: "180",
    volume: "1.501",
    temp_min: "2",
    temp_max: "5",
    clearance_ref: "Cold chain review 1",
    lot: "A102",
    value: "1500.005",
  })
  await field(dialog(p), "currency").selectOption("JPY")
  await expect(dialog(p)).toContainText("JPY 0 位小数")
  await expect(field(dialog(p), "value")).toHaveAttribute("step", "1")
  await button(dialog(p), "保存").click()
  await expect(field(dialog(p), "value")).toBeFocused()
  await field(dialog(p), "currency").selectOption("USD")
  await expect(field(dialog(p), "value")).toHaveAttribute("step", "0.01")
  await field(dialog(p), "currency").selectOption("KWD")
  await expect(dialog(p)).toContainText("KWD 3 位小数")
  await expect(field(dialog(p), "value")).toHaveAttribute("step", "0.001")
  await save(p)
  await expect(p.locator(".freight-table")).toContainText("KWD 1,500.005")
  await expect(p.locator(".freight-table")).toContainText("A102")
  await button(p, "更新单票合计").click()
  await save(p, "确认")
  await expect(p.locator(".cargo-compare")).toContainText("合计一致")
  await stage(p, "确认起飞", "运输中")
  await stage(p, "确认到达", "已到达")
  await stage(p, "登记放行", "已放行")
  await stage(p, "登记签收", "已签收")
  await p.reload()
  await expect(p.locator(".freight-table")).toContainText("A102")
  await p.setViewportSize({ width: 390, height: 900 })
  await noOverflow(p)
})

test("rank three air carriers, exclude a late option, revise, verify and withdraw the untouched quote", async ({
  page: p,
}) => {
  await login(p)
  await switchTo(p, training)
  await link(p, "智能作业台").click()
  await p.locator(".plan-signal").filter({ hasText: "PVG" }).click()
  const options = p.locator(".offer-option")
  await expect(options).toHaveCount(3)
  await expect(p.locator(".offer-option.excluded button")).toBeDisabled()
  await expect(p.locator(".offer-option.excluded")).toContainText("Meridian Air")
  await expect(p.locator(".offer-option.picked")).toContainText("Lumen Cargo")
  await expect(p.locator(".offer-evidence").first()).toContainText("250.5")
  const old = p.url()
  await button(p, "修订并重算").click()
  await dialog(p).getByLabel("选择策略").selectOption("speed")
  await fill(dialog(p), { reason: "客户确认需要最快服务" })
  await save(p, "确认")
  await expect(p.locator(".offer-option.picked")).toContainText("Orbit Freight")
  await expect(p).not.toHaveURL(old)
  await button(p, "生成待审报价").click()
  await expect(dialog(p)).toContainText("Orbit Freight")
  await save(p, "确认")
  await expect(p.locator(".plan-state")).toHaveText("已执行")
  const quote = p.locator('a[href^="/quotes/"].primary')
  await expect(quote).toBeVisible()
  await button(p, "撤回行动").click()
  await fill(dialog(p), { reason: "新的交期仍需确认" })
  await save(p, "确认")
  await expect(p.locator(".plan-state")).toHaveText("已撤回")
  await p.setViewportSize({ width: 390, height: 900 })
  await p.reload()
  await expect(p.locator(".plan-state")).toHaveText("已撤回")
  await noOverflow(p)
  await quote.click()
  await expect(p.locator("h1 .badge")).toContainText("作废")
})

test("turn a plain language request into an accountable follow-up and preserve feedback", async ({
  page: p,
}) => {
  await login(p)
  await switchTo(p, training)
  await fill(p, {
    instruction: "请检查 S" + day().slice(2, 4) + "80032 的单证问题，拟好给客户的跟进内容",
  })
  await button(p.locator(".plan-box"), "生成方案").click()
  await expect(p.locator(".plan-action-list")).toContainText("单证")
  await p.locator(".plan-execute .primary").click()
  await save(p, "确认")
  await expect(p.locator(".plan-state")).toHaveText("已执行")
  await button(p, "建议有效").click()
  await save(p, "确认")
  await p.reload()
  await expect(p.locator(".brief-inspect")).toContainText("已标为有效")
  await p.locator('a[href^="/tasks/"].primary').click()
  await expect(p.locator("h1")).toBeVisible()
})

test("show each air break and print the applied sales weight without exposing purchase breaks", async ({
  page: p,
}) => {
  await login(p)
  await link(p, "客户管理").click()
  await link(p, "青枫灯具").click()
  await button(p, "新建报价").click()
  const form = dialog(p)
  await field(form, "mode").selectOption("air")
  await fill(form, {
    origin: "CNPVG",
    destination: "USJFK",
    carrier: "River Air",
    goods: "简装灯具",
    weight: "92",
    volume: "0.420",
    buy: "5.62",
    sell: "7.41",
  })
  await button(form, "添加重量档").click()
  await fill(form, { "break-0-threshold": "100", "break-0-buy": "5.50", "break-0-sell": "6.10" })
  await expect(form.locator(".price-totals")).toContainText("610.00")
  await expect(form.locator(".price-totals")).toContainText("517.04")
  await save(p)
  await expect(p.locator(".weight-applied")).toContainText("进档 +100")
  await button(p, "批准报价").click()
  await save(p, "确认")
  const client = p.locator(".prose")
  await expect(client).toContainText("6.10 × 100")
  await expect(client).not.toContainText("517.04")
  await expect(client).not.toContainText("5.62")
  await noOverflow(p)
})
