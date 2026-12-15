// SPDX-FileCopyrightText: 2026 yangbobo2021
import { settle } from "./native-close"
import { oceanMovement } from "./native-ocean"
import { airMovement } from "./native-air"
import { test } from "./support"
import { staff, intake } from "./forwarder"

for (const mode of ["air", "ocean"] as const) {
  for (const direction of ["export", "import"] as const) {
    test(
      mode + " " + direction + " follows one instruction through handover, settlement and review",
      async ({ browser, page, add }) => {
        test.setTimeout(180000)
        const setup = await staff(browser, page, add, mode, direction)
        try {
          const file =
            await test.step("Original message, correction, two live rates, quote approval and job", () =>
              intake(setup))
          const movement = file.air
            ? await test.step("Air transport, two recoveries and release", () => airMovement(file))
            : await test.step("Ocean transport, short receipt, house release and return", () =>
                oceanMovement(file))
          await settle(file, movement)
        } finally {
          await setup.done()
        }
      },
    )
  }
}
