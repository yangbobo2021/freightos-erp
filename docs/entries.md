<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 从承运与商业发票准备申报

操作入口在 **报关与归类 → 进出口申报**。以当地有权人员的实际授权、资料和监管要求为准。企业内部单号、复核结论与外部受理号分开保存。`portfold.entry.v1` 是企业内部工作底稿格式。

## 准备

1. 在单票核对收发货人、运输方向、货物明细、件毛体、原产地及金额。把发票保存到本票单证并完成人工复核。先按[归类流程](tariff.md)关联相应法域及方向的核定品目，再准备[原产地、优惠或专项证明](dossiers.md)。
2. 选择“按单票准备”。系统分别按起运地和目的地整理两种方向的建议。若同货主、同路线、运输方式、法域、方向及进出口商存在已批准的申报，可查看参考单号并带入申报人、办事机构、代理身份和企业注册号。每次仍须核实授权、申报方式、程序、成交条款和具体地点。
3. 对于同一单票、同一法域和方向，可建立一份全票申报，或将不同货项分别交由多份分票申报处理。每份可有多张发票，每张最多 200 个明细行。同一货项可在一份申报的多张发票或多行中分配，同一申报范围不得重复使用原件或发票号。
4. “智能匹配发票”查阅本公司经复核的原件。按 SKU、批号、货描相似度、金额、毛重和件数对照可用货项。分数接近时保留其他候选并要求选择。历史计量单位只有在同款同产地已批记录一致时才会带入。查看匹配理由和原文行号，补充遗漏的净重、说明和监管凭据。

可识别的原文示例使用虚构资料，金额为行总额。支持常用中英文列名和分隔符，日期建议用年、月、日顺序书写。只有数量和单价时，会试算本行总额。扫描件须先核实文字层或 OCR。缺列、跨页和错位可能需要人工补录。

```text
Invoice No. EXAMPLE-5
Date: 2026-01-20
Currency: GBP
Line,SKU,Description,Qty,Unit,Amount,Net kg,Gross kg,Packages
5,REF,Printed reference books,4,PCS,98.50,9.55,10,1
Total: GBP 98.50
```

## 核对与更正

- 每张发票逐项按币种精度核对总额。净重不得超过毛重。允许同一货项的附加行记零件，所有行合计须等于货项的包装件数和毛重。申报价值与运输资料有出入、产地或税号冲突、更换原件、修改匹配结果时，应提供可复查的理由。多个货币分别合计。
- 提交前核验品目、货项版本、原件、经核实的证明覆盖范围及[贸易控制](controls.md)。每次提交生成独立底稿与 SHA-256。经办人和复核人必须分离。复核退回、主动撤回或更正后再次送审保留旧版，可对照关键字段。最近 20 版支持直接下载内部工作底稿。
- 原件复核版本变化、证明撤销或归类关联停用会建立任务。对于已递交的业务，应先核实外部处理状态。放行后如需维持原结果，主管须记录主管机关确认的依据。系统检查适用的放行时点、实际货项、原参与方和申报范围，未满足条件时阻止后续放货。仅有内部审批不能解除放行限制。
- 按客户委托在系统外申报且没有在本公司建立该范围的申报记录时，单票仍保留原有凭据工作流。监管接入和强制申报规则须按业务范围分别开通。

## 对照依据

本地工作底稿分离运输单证、主体、估价、商品行和证明，供编排及审计。国际数据结构参考 [WCO Data Model](https://www.wcoomd.org/datamodel) 和 [WCO Data Model App](https://datamodel.wcoomd.org/)。估价方法的适用先后及条件须根据 [WTO 海关估价说明](https://www.wto.org/english/tratop_e/cusval_e/cusval_info_e.htm) 和申报地规定核实。参见英国 [进口申报指引](https://www.gov.uk/government/publications/cds-uk-trade-tariff-volume-3-import-declaration-completion-guide)、[估价和税款栏目](https://www.gov.uk/government/publications/cds-uk-trade-tariff-volume-3-import-declaration-completion-guide/group-4-valuation-information-and-taxes)及[出口申报指引](https://www.gov.uk/government/publications/uk-trade-tariff-cds-volume-3-export-declaration-completion-guide)。本地测试只验证业务规则和审查路径。
