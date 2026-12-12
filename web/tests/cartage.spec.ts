// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, dialog, field, fit, save, lookup, unique } from "./support"
import { day } from "../src/labels"
import { points } from "./road"

test("book pickup and delivery across sites and keep the prior window on rescheduling", async ({
  page: p,
  add,
}) => {
  const { id } = await points(add)
  const reference = unique()
  await p.goto("/work/road-orders")
  await open(p, "新建提送委托", {
    reference,
    ready: day(1) + "T08:30",
    collect_by: day(1) + "T12:00",
    due_from: day(1) + "T11:00",
    due: day(1) + "T19:00",
    goods: "Printed books",
    packages: "3",
    weight: "242",
    volume: "1.12",
    evidence: "Booked on paper",
  })
  const form = dialog(p)
  await lookup(p, "customer", "Book Club " + id)
  await field(form, "kind").selectOption("ltl")
  await field(form, "purpose").selectOption("main")
  await lookup(p, "loading", "A" + id)
  await lookup(p, "unloading", "B" + id)
  await save(p, "保存")
  await expect(p.locator("h1 .badge")).toHaveText("待派车")
  await expect(p.locator("main")).toContainText(reference)
  await open(p, "更新窗口", { due: day(2) + "T15:00", evidence: "Receiver asked for an extra day" })
  await save(p)
  await expect(p.locator("main")).toContainText("Receiver asked for an extra day")
  await p.setViewportSize({ width: 390, height: 840 })
  await fit(p)
  await open(p, "撤销委托", { evidence: "Cancelled in writing" })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已撤销")
})
