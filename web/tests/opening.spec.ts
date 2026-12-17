// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { execFileSync } from "node:child_process"
import { readFileSync } from "node:fs"
import { day } from "../src/labels"
import {
  test,
  button,
  link,
  fill,
  field,
  save,
  fit,
  unique,
  dialog,
  colleague,
  currentRecord,
} from "./support"

const header = { system: "Prior provider", cutoff: day(-6), evidence: "Signed statement 782" }
async function check(p: Page, buffer: Buffer, name = "register.csv", action = "预检文件") {
  await field(p, "file").setInputFiles({
    name,
    buffer,
    mimeType: name.endsWith(".csv")
      ? "text/csv"
      : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  })
  await button(p, action).click()
  await expect(p.locator(".ob-results,.ob .info").first()).toBeVisible()
}
async function approve(p: Page, label = "批准交接") {
  await button(p, label).first().click()
  await fill(dialog(p), { comment: "Source and independent summary confirmed" })
  await save(p, "确认批准")
}
async function file(p: Page, label: string) {
  const watch = p.waitForEvent("download")
  await button(p, label).click()
  return readFileSync(await (await watch).path())
}

test("Cut over a residual invoice, review a held return and reproduce the original source", async ({
  page: p,
  browser,
  add,
}) => {
  const suffix = unique()
  const party = "Reconcile " + suffix
  const client = await add("customers", { name: party })
  const peer = await colleague(browser, add, "finance")
  try {
    const invoice = "INV-" + suffix
    const source = (balance: number) =>
      Buffer.from(
        [
          "external,party_number,party,direction,invoice,issued_on,due_on,currency,original,settled,credits,balance,item,job_reference",
          [
            suffix,
            client.number,
            party,
            "AR",
            invoice,
            day(-52),
            day(-22),
            "USD",
            1000,
            400,
            0,
            balance,
            "Freight",
            "L-20",
          ].join(","),
        ].join("\n"),
      )
    await p.goto("/charges")
    await link(p, "期初往来").click()
    await link(p, "新建交接").click()
    await fill(p, header)
    await check(p, source(500))
    await expect(p.locator(".ob-issues")).toContainText("第 2 行")
    await expect(button(p, "提交复核")).toHaveCount(0)
    await check(p, source(600))
    await expect(p.locator(".ob-results")).toBeFocused()
    await button(p, "修改资料").click()
    await expect(field(p, "system")).toBeFocused()
    await button(p, "预检文件").click()
    await expect(p.locator(".ob-results")).toBeFocused()
    const control = p.getByLabel("应收 · USD", { exact: true })
    await expect(control).toBeEmpty()
    await control.fill("601")
    await expect(button(p, "提交复核")).toBeDisabled()
    await control.fill("600.0")
    await p.setViewportSize({ width: 375, height: 785 })
    await fit(p)
    await p.locator(".ob-show").click()
    await expect(dialog(p)).toContainText("USD 400.00")
    await button(p, "返回明细").click()
    await button(p, "提交复核").click()
    await expect(p).toHaveURL(/opening-balances\/\d+$/)
    await expect(button(p, "撤回")).toBeVisible()
    await expect(button(p, "批准交接")).toHaveCount(0)
    await fit(p)
    const path = new URL(p.url()).pathname
    await peer.goto(path)
    expect((await file(peer, "下载原件")).equals(source(600))).toBeTruthy()
    await approve(peer)
    await expect(peer.locator(".ob-lines")).toContainText("未结 USD 600.00")
    const entry = await currentRecord(peer, path)
    const charge = entry.links[2]
    await link(peer, charge.number).click()
    await expect(peer.getByText("USD 600.00", { exact: true }).first()).toBeVisible()
    await peer.getByRole("link", { name: /来源单据/ }).click()
    await expect(peer).toHaveURL(p.url())
    await button(peer, "申请转回").click()
    await fill(dialog(peer), { reason: "Wrong branch. Return for corrected statement." })
    await save(peer, "提交申请")
    await expect(peer.locator(".ob-lines")).toContainText("转回待复核")
    await expect(button(peer, "批准转回")).toHaveCount(0)
    await button(p, "刷新").click()
    await approve(p, "批准转回")
    await expect(p.locator(".ob-lines")).toContainText("已转回")
    await fit(p)
    await p.goto("/opening-balances")
    await p.getByRole("searchbox").fill(invoice)
    await expect(link(p, entry.number)).toBeVisible()
  } finally {
    await peer.close()
  }
})

test("Resume an air import from the published workbook, its original milestones and assigned work", async ({
  page: p,
  browser,
  add,
}) => {
  const suffix = unique()
  test.setTimeout(110000)
  const party = "Sky " + suffix
  const client = await add("customers", { name: party })
  const peer = await colleague(browser, add, "manager")
  const serial = parseInt(suffix.slice(-5), 16) + 3000000
  const mbl = "999-" + serial + (serial % 7)
  const house = "AW" + suffix
  try {
    await p.goto("/shipments")
    await link(p, "在办交接").click()
    await button(p, "EN").click()
    await link(p, "New cutover").click()
    const sheet = await file(p, "Download template")
    const data = {
      jobs: [
        {
          external: suffix,
          party_number: client.number,
          party,
          opened_on: day(-58),
          mode: "air",
          direction: "import",
          origin: "PVG",
          destination: "LAX",
          category: "general",
          equipment: "LOOSE",
          quantity: 1,
          stage: "departed",
          master: suffix,
          direct: "false",
          booking: "PRE-" + suffix,
          hbl: house,
          goods: "Samples",
          packages: 4,
          weight: "45.750",
          volume: "1.142",
          owner: "lin.test",
          followup: "Verify arrival " + suffix,
          due_on: day(-5),
        },
      ],
      masters: [
        {
          master: suffix,
          mode: "air",
          direction: "import",
          origin: "PVG",
          destination: "LAX",
          carrier: "Example Air",
          vessel: "Freighter",
          voyage: "T100",
          mbl,
          etd: day(-10),
          eta: day(-7),
        },
      ],
      events: [
        { external: suffix, stage: "booked", occurred_on: day(-13), evidence: "Pre-alert E55" },
        { external: suffix, stage: "departed", occurred_on: day(-10), evidence: "Movement T100" },
      ],
    }
    const workbook = execFileSync(
      "../.venv/bin/python",
      [
        "-c",
        `import io,json,sys,openpyxl
b=openpyxl.load_workbook(io.BytesIO(sys.stdin.buffer.read()))
assert set(b.sheetnames)=={"jobs","masters","events","legs","cargo","boxes"}
for tab,items in json.loads(sys.argv[1]).items():
    cols=[c.value for c in b[tab][1]]
    for item in items:
        assert item.keys() <= set(cols)
        b[tab].append([item.get(k) for k in cols])
out=io.BytesIO()
b.save(out)
sys.stdout.buffer.write(out.getvalue())`,
        JSON.stringify(data),
      ],
      { input: sheet },
    )
    await fill(p, header)
    await check(p, workbook, "prior-air.xlsx", "Check file")
    await expect(p.locator(".ob-results")).toContainText("Gross kg")
    await p.getByRole("searchbox").fill(mbl)
    await p.locator(".ob-show").click()
    await expect(dialog(p)).toContainText("Movement T100")
    await expect(dialog(p)).toContainText("Verify arrival")
    await button(p, "Back to lines").click()
    for (const [label, v] of Object.entries({
      Shipments: "1",
      "New masters": "1",
      Containers: "0",
      "Total pieces": "4",
      "Gross kg": "45.75",
    }))
      await p.getByLabel(label, { exact: true }).fill(v)
    await button(p, "Submit for review").click()
    await expect(p).toHaveURL(/opening-shipments\/\d+$/)
    const path = new URL(p.url()).pathname
    await peer.goto(path)
    await peer.setViewportSize({ width: 390, height: 844 })
    await fit(peer)
    await approve(peer)
    await expect(peer.locator(".ob-lines")).toContainText(house)
    await expect(peer.locator(".ob-lines a[href^='/shipments/']")).toHaveCount(1)
    const entry = await currentRecord(peer, path)
    expect(entry.links[2].stage).toBe("departed")
    await link(peer, entry.links[2].number).click()
    await expect(peer.locator(".job-head")).toContainText(day(-58))
    await peer.getByRole("link", { name: new RegExp(entry.number) }).click()
    await peer.locator(".ob-lines a[href^='/tasks/']").click()
    await expect(peer.locator("main")).toContainText("Verify arrival " + suffix)
    const oldInvoice = "ARR-" + suffix
    const prior = Buffer.from(
      [
        "external,party_number,party,direction,invoice,issued_on,due_on,currency,original,settled,credits,balance,item,job_reference",
        [
          "I" + suffix,
          client.number,
          party,
          "AR",
          oldInvoice,
          day(-50),
          day(-20),
          "USD",
          1000,
          400,
          0,
          600,
          "Handling",
          suffix,
        ].join(","),
      ].join("\n"),
    )
    await p.goto("/opening-balances/new")
    await fill(p, header)
    await check(p, prior, "prior-air.csv", "Check file")
    await p.getByLabel("Receivable · USD", { exact: true }).fill("600")
    await button(p, "Submit for review").click()
    await expect(p).toHaveURL(/opening-balances\/\d+$/)
    const balances = new URL(p.url()).pathname
    await peer.goto(balances)
    await approve(peer)
    const current = entry.links[2].number
    await link(peer, current).click()
    const priorView = peer.locator(".prior")
    await expect(priorView).toContainText("未结")
    await expect(priorView).toContainText("600.00")
    await fit(peer)
    await priorView.getByRole("link", { name: new RegExp(oldInvoice) }).click()
    await button(peer, "登记收款").click()
    await fill(dialog(peer), { reference: "RC" + suffix, paid_on: day(), amount: "401.57" })
    await save(peer)
    await expect(peer.locator("main")).toContainText("198.43")
    await peer.getByRole("link", { name: new RegExp(current) }).click()
    await expect(priorView).toContainText("401.57")
    await expect(priorView).toContainText("198.43")
    await button(priorView, "核对收付").click()
    await expect(dialog(peer)).toContainText("未结 198.43")
    await expect(dialog(peer)).toContainText("未分摊至本票毛利")
    await expect(dialog(peer)).toContainText(oldInvoice)
  } finally {
    await peer.close()
  }
})
test("Withdraw a cutover while a manager is reviewing and preserve the audit trail", async ({
  page: p,
  browser,
  add,
}) => {
  const suffix = unique()
  const party = "Takeover " + suffix
  const client = await add("customers", { name: party })
  const peer = await colleague(browser, add, "ops")
  const viewer = await colleague(browser, add, "auditor")
  try {
    await peer.goto("/settings")
    await expect(link(peer, "期初往来")).toHaveCount(0)
    await link(peer, "在办单票交接").click()
    await link(peer, "新建交接").click()
    await fill(peer, header)
    const raw = Buffer.from(
      "external,opened_on,party_number,party,mode,direction,origin,destination,category,equipment,quantity,stage,direct,packages,weight\n" +
        [
          suffix,
          day(-15),
          client.number,
          party,
          "air",
          "import",
          "PVG",
          "LAX",
          "general",
          "LOOSE",
          1,
          "draft",
          "true",
          8,
          15,
        ].join(","),
    )
    await check(peer, raw)
    await expect(peer.locator(".ob-results")).toContainText("尚未分派 1 票")
    // Choose the evidence field as soon as the source becomes editable, before the next paint.
    const evidence = field(peer, "evidence")
    await evidence.evaluate((input: HTMLInputElement) => {
      const unlocked = new MutationObserver(() => {
        if (input.matches(":disabled")) return
        unlocked.disconnect()
        input.focus()
        input.select()
      })
      unlocked.observe(input.closest("fieldset")!, { attributes: true, attributeFilter: ["disabled"] })
    })
    await button(peer, "修改资料").click()
    await peer.evaluate(() => new Promise<void>((done) => requestAnimationFrame(() => done())))
    await peer.keyboard.insertText("Revised report 237")
    await expect(field(peer, "system")).toHaveValue(header.system)
    await expect(evidence).toHaveValue("Revised report 237")
    await button(peer, "预检文件").click()
    for (const [label, value] of Object.entries({
      单票数: "1",
      新主单数: "0",
      柜数: "0",
      总件数: "8",
      "总毛重 kg": "15.0",
    }))
      await peer.getByLabel(label, { exact: true }).fill(value)
    await button(peer, "提交复核").click()
    await expect(peer).toHaveURL(/opening-shipments\/\d+$/)
    const path = new URL(peer.url()).pathname
    await p.goto(path)
    await expect(p.locator(".heading")).toContainText("Prior provider ·")
    await expect(p.locator(".ob-meta")).toContainText("Revised report 237")
    await button(p, "批准交接").first().click()
    await fill(dialog(p), { comment: "Reviewed initial batch" })
    await button(peer, "撤回").click()
    await fill(dialog(peer), { comment: "Revised customer instructions" })
    await save(peer, "撤回")
    await expect(peer.locator(".heading")).toContainText("已撤回")
    await button(dialog(p), "确认批准").click()
    await button(dialog(p), "返回并刷新记录").click()
    await expect(p.locator(".heading")).toContainText("已撤回")
    await viewer.goto(path)
    await expect(viewer.locator(".ob-meta")).toContainText("Revised customer instructions")
    await expect(button(viewer, "退回")).toHaveCount(0)
    expect((await file(viewer, "下载原件")).equals(raw)).toBeTruthy()
    expect((await currentRecord(viewer, path)).links).toEqual({})
    await viewer.goto("/opening-shipments/new")
    await expect(viewer.locator(".ob-lines")).toBeVisible()
    await expect(link(viewer, "新建交接")).toHaveCount(0)
    await expect(field(viewer, "file")).toHaveCount(0)
  } finally {
    await peer.close()
    await viewer.close()
  }
})
