<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# railexchange: 中国与国际铁路电子单证交接

## 意图

使铁路单证、操作和承运伙伴可以核对同一批次、运段与版次的信息，保留每次对外交接、异常处理和正本依据。

## 外部行为

### railexchange-1

当中国境内电子运单需要交接时，系统应从已复核运单按承运约定生成可核对的收发方、办理站、专线、车箱、货项、承运期限、费用、封志与随附材料。

### railexchange-2

当按欧洲或国际联运约定交接电子运单时，系统应区分 CIM、SMGS 和共同运单的字段与转换站，保留承运区段、分批对应与重办前单。

### railexchange-3

在提交给运营方之前，系统应对人员、交易方、授权、外部办理渠道及复核后的源单版本做独立检查，保留交接文件原文与凭据。

### railexchange-5

当收到电子回件时，系统应按原单版本核对承运方与原文，逐项定位标识、站点、货物、车号及数量差异，保留不符记录并阻止采纳冲突结果。

### railexchange-6

当业务人员使用已核对的原始单证时，系统应从本票原文定位匹配片段，标记有歧义和需人工补核的项目，限制重复采用。

### railexchange-7

在交接完成时，系统应保留对方签认及凭证来源、独立核验和历次回件，禁止将收件或退回直接作为正式承运，关联前单与转换处置。

## 验证

### railexchange-4

集成测试应验证境内车箱和随附材料 [[railexchange-1](#railexchange-1)]、国际运单及重办边界 [[railexchange-2](#railexchange-2)]、独立核验和版本控制 [[railexchange-3](#railexchange-3)]。

### railexchange-8

集成测试应验证回件冲突与更正 [[railexchange-5](#railexchange-5)]、原文定位和原件保护 [[railexchange-6](#railexchange-6)]、实际签认和撤销追踪 [[railexchange-7](#railexchange-7)]。
