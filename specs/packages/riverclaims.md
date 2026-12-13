<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# riverclaims: 驳运货差与索赔

## 意图

让现场、调度、客服和主管共用同一份驳运交接差异，分开处理实货和索赔。

## 外部行为

### riverclaims-1

当现场报告短少、破损或封志变化时，系统应核实当前卸船货批、原始船箱、交接时间与本次实测值，拦截无变化、增加货物或重复报告。

### riverclaims-2

当主管处理报告时，系统应分离经办和复核，未决时禁止直接卸船，放行需有关方授权、保管要求和案件编号。

### riverclaims-4

当交接出现获批差异时，系统应以获批件重封志办理卸交、续程接装和签收，保留原始申报和历次交接，不自动修改其他申报。

### riverclaims-5

当现场已经完成货差卸交时，系统应创建索赔跟踪任务，按责任方回执结案，签收底单应携带差异信息，仍有未结事项时不得关单。

## 验证

### riverclaims-3

集成测试应验证现场核对 [[riverclaims-1](#riverclaims-1)] 和隔离复核 [[riverclaims-2](#riverclaims-2)]。

### riverclaims-6

集成测试应验证续程及签收值 [[riverclaims-4](#riverclaims-4)] 和跟踪结案 [[riverclaims-5](#riverclaims-5)]。
