# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only procedures follow the same reporting entitlements as the glossary."""

from ..actions.guidance import Path

PATHS = (
    Path(
        "profit.report",
        "核对预计和实际毛利|Compare projected and actual profit",
        "/analytics?report=profit",
        (
            "经营分析|Analytics",
            "业务毛利|Job profitability",
            "核对期间与币种|Check period and currency",
            "实际业务毛利|Actual gross profit",
        ),
        "按单据业务日期选择期间，逐币种核对；统一折算需有效汇率表。|Choose a period by business date. Compare by currency or use an approved rate table.",
        "预计值含未开账预估。实际数按已开齐的未税收入减成本，剔除代收代付，单独核对缺项。|Projections include estimates. Actuals use fully billed net revenue less net cost, excluding pass-throughs. Check missing items separately.",
        "",
        read_term="profit.projected",
    ),
)

SUGGESTIONS = {
    k: ("profit.report",)
    for k in ("profit.projected", "profit.ratio", "shipments.actual_profit", "shipments.margin_pct")
}
