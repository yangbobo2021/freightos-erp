<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# shortdelivery: 短少与经核准的交付范围

## 意图

让目的地操作员在保留原委托、点收差异和费用的前提下，按实际可交付数量和客户授权组织派送。

## 外部行为

### shortdelivery-1

当枢纽末段核实可交件数少于原委托时，系统应在该票登记待核对的差异，保留已完成分段、原件数和处置依据。

### shortdelivery-2

当海运货项在核实补回、索赔或调整后仍短少时，系统应逐项识别缺口，避免用其他货项的溢收抵销。

### shortdelivery-3

当目的地准备按短少后的实数交付时，系统应要求保留实际件重、交付内容、客户同意和余货处置依据。

### shortdelivery-4

当交付内容待核准时，系统应由另一位有权人员复查来源，保留退回、修订和核准记录并以来源更新待办。

### shortdelivery-6

当末端委托早于差异核准时，系统应保留旧版并阻止以原件数继续交付，已有承运约定时更新委托须有承运人回执。

### shortdelivery-7

当重新安排或确认末端提货时，系统应沿用已核准的交付范围并核实提货与授权次序，禁止以差异核准替代清关、放货或实际签收。

### shortdelivery-8

当确认签收时，系统应核对全部可交件数、单票状态和授权，禁止将全损当作正常交付。

### shortdelivery-9

当查看该票或外部副本时，系统应分清原委托与核准件数，保护内部凭据及费用且保留原收付记录。

### shortdelivery-11

当整箱已由末端承运人提走后才拆箱发现差异时，系统应保留原提柜范围，经核实箱内货物、客户授权和承运回执后按实数签收，已有签收记录覆盖核准数量时禁止重复增加签收件数。

### shortdelivery-12

当没有有效末端委托时，系统应要求经办人按实收凭单登记核准数量、签收方和时间。

### shortdelivery-14

当一票历史委托没有登记件数且没有点收差异时，系统应保留原有签收及授信复核流程，统计时标明件数缺失。

### shortdelivery-15

当已有点收差异而原委托件数不足以核实时，系统应要求核实原委托，禁止推算零件数或按通常签收放行。

### shortdelivery-17

当末端各来源均已核实且整票为零件可交时，经办人应可另行申请未交付结案，提交在最后核实之后取得的客户书面指示、差异处置、相关监管及单证处理和费用核对的依据。

### shortdelivery-18

当申请未交付结案时，系统应拒绝有提货、实际交付、待撤销末端委托、未结差异、矛盾点收或不完整来源的单票，禁止借此处分仅受损或部分短少的货物。

### shortdelivery-19

当另一位主管决定是否批准时，系统应复查最新事实、单票阶段、相关业务限制、单证、费用、还箱和待办，仅允许忽略该次核对本身，保留退回和再次申请的历史。

### shortdelivery-20

当批准未交付结案时，系统应同时关闭本次核对和单票，保留业务与核销，禁止登记放货、签收、取消、自动免账或重复结案。

### shortdelivery-22

当主管确认未交付结案日期时，系统应拒绝早于本票最后一次账务变动的日期。

## 验证

### shortdelivery-5

集成测试应验证枢纽短少 [[shortdelivery-1](#shortdelivery-1)]、逐项核实海运差异 [[shortdelivery-2](#shortdelivery-2)]、客户授权 [[shortdelivery-3](#shortdelivery-3)] 和独立核准 [[shortdelivery-4](#shortdelivery-4)]。

### shortdelivery-10

系统测试应覆盖提前委托的更正 [[shortdelivery-6](#shortdelivery-6)] 和多段条件 [[shortdelivery-7](#shortdelivery-7)]，集成测试应验证签收件数 [[shortdelivery-8](#shortdelivery-8)] 和内部及承运人副本 [[shortdelivery-9](#shortdelivery-9)]。

### shortdelivery-13

集成测试应核实提柜后的点收边界 [[shortdelivery-11](#shortdelivery-11)] 及直接签收核对 [[shortdelivery-12](#shortdelivery-12)]。

### shortdelivery-16

集成测试应覆盖未登记数量的历史委托 [[shortdelivery-14](#shortdelivery-14)] 和有点收凭据的缺项 [[shortdelivery-15](#shortdelivery-15)]。

### shortdelivery-21

集成测试应覆盖授权和凭据时间 [[shortdelivery-17](#shortdelivery-17)]、末端委托和实物冲突 [[shortdelivery-18](#shortdelivery-18)]、独立复核与并发变更 [[shortdelivery-19](#shortdelivery-19)] 及结案后状态与收付 [[shortdelivery-20](#shortdelivery-20)]。

### shortdelivery-23

集成测试应核对未交付结案的实际收付、日期冲突及保留凭据 [[shortdelivery-22](#shortdelivery-22)]。
