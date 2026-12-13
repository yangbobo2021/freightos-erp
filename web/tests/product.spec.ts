// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, dialog, field, open, fit } from "./support"

test("work with forwarding alone and do not offer operator roles or workspaces", async ({
  page,
  add,
}) => {
  void add
  const profile = await (await page.request.get("/api/session/")).json()
  expect(profile.workspaces[0].extensions).toEqual([])
  await page.goto("/work")
  await expect(page.locator('.work-catalog [href="/work/air-files"]')).toBeVisible()
  for (const slug of ["ocean-bookings", "exchange-rates", "dossiers", "hub-stations"])
    await expect(page.locator('.work-catalog [href="/work/' + slug + '"]')).toBeVisible()
  for (const slug of [
    "fleets",
    "rail-wagons",
    "river-fleet",
    "storage-bills",
    "yards",
    "inbound",
    "entries",
    "orders",
  ])
    await expect(page.locator('[href="/work/' + slug + '"]')).toHaveCount(0)
  await page.goto("/work/fleets")
  await expect(page.getByText("本岗位没有该项业务。")).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/settings")
  await open(page, "邀请成员")
  const roles = field(dialog(page), "role")
  await expect(
    roles.locator(
      'option[value="gate"],option[value="driver"],option[value="counter"],option[value="handler"]',
    ),
  ).toHaveCount(0)
  await expect(
    roles.locator('option[value="finance"],option[value="ops"],option[value="manager"]'),
  ).toHaveCount(3)
  await fit(page)
})
