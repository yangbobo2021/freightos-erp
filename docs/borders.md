<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 区域申报规则与交接

## 在分支机构启用

1. 在「报关与归类 → 地区申报规则 → 按地区起草」选择国家或地区、进口或出口、可选的运输方式。系统预填下面的交接核对项，也允许直接制定本地规则。
2. 关务按当地授权和业务类别核对、删改字段并设置版本、适用期、接收方及附加文件。自定义代码可限制允许值，数字串可保留前导零。许可和优惠条件只在相关商品行生效。商品编码位数填 0 表示未加位数约束。
3. 主管用独立账号核实后启用。同编号一版生效，新版替代前版，已停用或已替代的规则不能继续准备新交接。不同申报场景使用不同编号。换版前先确认生效日，新版获批立即替代旧版。强制申报自开始日生效，适用期结束仍要求办理，直到明确停用或替代。到期后须先更新可用规则，或由主管确认停止强制要求。
4. 对应出口起点和进口终点的强制规则在通关与放货时检查，过境和第三国业务分侧核对。匹配以单票主运输方式为准。境内运输独立管理。强制要求是有有效申报并经放行，允许同一法域内不同适用规则办理。没有勾选的规则仅用于办理，已建申报的版本和货项检查仍然适用。
5. 在「申报交接与回执」选择已核准申报，匹配有效规则并确认授权。核对当地资料、增补指定类型的已复核原件，再由另一位主管复核。补充资料或核准版变动时先撤回交接。每次撤回、退回和重建都保留编号与依据。

## 建议的来源

本票表头和原始发票行按字段来源预填。跨票参考仅取本公司同一规则版本、客户、申报双方标识、主运输方式的最近 60 份清关交接。商品行还须匹配归类编码、原产地与货号。只有一项超过有值样本的一半才带入，显示采用频数。按原票、核准版本、建议来源和单证摘要重新核对后才允许送审。经办人修改已有建议需要留下依据。

发票、货项、原产地及许可的校验见[申报底稿](entries.md)。补充单证需来自同一单票且已复核。多个候选由人工选择。交接记录冻结申报摘要、地区规则、逐行补充及文件清单。

## 地区参考清单

参考核对项用于公司内部工作底稿。各栏由本地专业人员按有效版本决定是否启用。它们不具备法定申报规范的完备性，也不代表已取得主管机关准入。选择代理、门户、线下或接口只记录交接渠道。有关税则、监管方式、授权、数据要求和例外，需依当地有效资料核实。

| 范围 | 起草参考 | 本系统建议核对 | 官方来源 |
| --- | --- | --- | --- |
| CN | 中国 · 单一窗口 | 收发货人、贸易国、征免、商品要素、法定数量和单位 | [主管机构资料](https://www.singlewindow.cn/fs/STADOCROOT/09/B2/AE/C3E3F190560D2FCBCE8FF5C7ED.pdf) · [流程参考](https://www.mofcom.gov.cn/zcfb/zgdwjjmywg/art/2024/art_3852cc22860442398ced2db7b5d112d7.html) · [补充资料](https://www.mofcom.gov.cn/zcfb/zgdwjjmywg/art/2026/art_84b659d3c0c04fb0b09c8d3490c81239.html) |
| GB | 英国 · CDS | LRN、EORI、申报类型、附加程序和单证索引 | [主管机构资料](https://developer.service.hmrc.gov.uk/guides/customs-declarations-end-to-end-service-guide/documentation/submitting-import-and-export-customs-declarations.html) · [流程参考](https://developer.service.hmrc.gov.uk/guides/customs-declarations-end-to-end-service-guide/documentation/notifications.html) · [补充资料](https://www.gov.uk/government/publications/uk-trade-tariff-cds-volume-3-export-declaration-completion-guide/general-notes-on-reading-data-element-completion-rules) |
| EU | 欧盟成员国 · 进口与 AES 出口 | 按成员国分别核准 EORI、地方法规补充项、参考编号及进出境机构 | [主管机构资料](https://taxation-customs.ec.europa.eu/customs/customs-procedure-imports-and-exports/customs-operations/economic-operators-registration-and-identification-number-eori_en) · [流程参考](https://taxation-customs.ec.europa.eu/online-services/online-services-and-databases-customs/automated-export-system-aes_en) |
| US | 美国 · ACE / AES | 进口的主体、类型与关口，出口的 USPPI、SRN 及委托信息 | [主管机构资料](https://www.help.cbp.gov/s/article/Article1844) · [流程参考](https://www.census.gov/help/topics/faq.what-is-the-aes-filing-process.html) |
| CA | 加拿大 · CBSA / CARM / CERS | 货物控制号、放行机构与核算依据，出口承运方资料 | [主管机构资料](https://www.cbsa-asfc.gc.ca/publications/dm-md/d17/d17-1-4-eng.html) · [流程参考](https://cbsa-asfc.gc.ca/services/export/cers-guide-scde-eng.html) · [补充资料](https://cbsa-asfc.gc.ca/import/guide-6-eng.html) |
| AU | 澳大利亚 · ICS | 货主标识、申报类别、装卸地及统计项 | [主管机构资料](https://www.abf.gov.au/importing-exporting-and-manufacturing/importing/how-to-import/import-declaration) · [流程参考](https://www.abf.gov.au/importing-exporting-and-manufacturing/exporting/how-to-export/export-declaration) |
| SG | 新加坡 · TradeNet | 贸易商标识、准证类型、收放货点 | [主管机构资料](https://www.customs.gov.sg/doing-business/import-operations/import-procedures/types-of-import-permits/) · [流程参考](https://www.customs.gov.sg/doing-business/export-operations/export-procedures/types-of-export-permits/) · [补充资料](https://www.customs.gov.sg/doing-business/quick-links-for-traders/tradenet/what-you-need-to-know-about-tradenet/) |
| NZ | 新西兰 · TSW | 客户和申报员代码、供应商信息或装运港 | [主管机构资料](https://www.customs.govt.nz/business/import/lodge-your-import-entry) · [流程参考](https://www.customs.govt.nz/business/export/clear-your-exports) · [补充资料](https://www.customs.govt.nz/business/trade-single-window-tsw) |
| JP | 日本 · NACCS | 货物地点、船舶或航班、统计细号 | [主管机构资料](https://www.customs.go.jp/english/c-answer_e/imtsukan/1106_e.htm) · [流程参考](https://www.customs.go.jp/english/c-answer_e/extsukan/5008_e.htm) |
| KR | 韩国 · UNI-PASS | 主体识别、运单、用途 | [主管机构资料](https://www.customs.go.kr/kcs/cm/cntnts/cntntsView.do?cntntsId=817&mi=2819) · [流程参考](https://www.customs.go.kr/kcs/na/ntt/selectNttInfo.do?mi=2889&nttSn=21031&nttSnUrl=search) |
| IN | 印度 · ICEGATE | IEC、口岸、随附单证索引 | [主管机构资料](https://www.icegate.gov.in/guidelines/electronic-filing/e-filing-messages) · [流程参考](https://www.icegate.gov.in/guidelines/electronic-filing/message-filing-guidelines) |
| BR | 巴西 · Siscomex | 区分进口和出口，核对产品目录、单证和适用限制 | [主管机构资料](https://www.gov.br/pt-br/servicos/declarar-mercadorias-importadas) · [流程参考](https://www.gov.br/receitafederal/pt-br/assuntos/aduana-e-comercio-exterior/manuais/exportacao-portal-unico/introducao/a_declaracao_unica_de_exportacao_due) |
| MX | 墨西哥 · Pedimento | 代理授权、海关及分区、电子凭证索引 | [主管机构资料](https://wwwmat.sat.gob.mx/tramites/73758/transmite-tu-cove) · [流程参考](https://wwwmatnp.sat.gob.mx/tramites/78386/envia-tus-documentos-anexos-al-pedimento-para-agilizar-el-despacho-aduanero) |
| ZA | 南非 · SARS | 客户编号、申报机构、货物地点及程序 | [主管机构资料](https://www.sars.gov.za/customs-and-excise/goods-declaration/) · [流程参考](https://www.sars.gov.za/customs-and-excise/import-export-and-transit/exports/) |
| AE | 阿联酋 · 迪拜关区 | 迪拜客户代码、进出关口、区内主体 | [主管机构资料](https://www.dubaicustoms.gov.ae/en/mobile/Pages/ServiceDescription.aspx?serviceid=18) · [流程参考](https://www.dubaicustoms.gov.ae/en/OpenData/Publications/DC_M2Brochure_En.pdf) |
| HK | 中国香港 · 贸易报关 | 公司标识、实际进出口日、统计单位 | [主管机构资料](https://www.customs.gov.hk/en/service-enforcement-information/cargo-clearance/import-export-declaration/) · [流程参考](https://www.customs.gov.hk/en/service-enforcement-information/trade-facilitation/single-window/what-is-tsw/index.html) |
| CH | 瑞士 · e-dec 与 Passar | 按迁移进度确认使用渠道、货物与运输申报关联 | [主管机构资料](https://www.bazg.admin.ch/en/passar-import) · [流程参考](https://www.bazg.admin.ch/en/exportation-checklist-with-passar) · [补充资料](https://www.bazg.admin.ch/en/electronic-customs-declaration-e-dec-import) |
| TW | 中国台湾 · 貨物通關 | 主体识别、进出港和规格 | [主管机构资料](https://web.customs.gov.tw/etaipei/singlehtml/1328) · [流程参考](https://web.customs.gov.tw/etaipei/singlehtml/1331) |
| ID | 印度尼西亚 · PIB / PEB | 主体登记、类型、货物地点和口岸 | [主管机构资料](https://beacukai.go.id/faq-impor-untuk-dipakai) · [流程参考](https://beacukai.go.id/faq-tatalaksana-ekspor) |

欧盟分支按各成员国生成独立的配置草稿，成员国接口、附加申报和授权仍需分别核实。迪拜参考只适用于相应关区。其他地区可从本地定义开始。自动测试逐一核对清单中的 45 个国家或地区、两个方向能形成可编辑规则，不将表单可用计为海关直连或法域验收通过。
## 代理交接与原始回执

通过独立复核的交接允许经办岗位下载指定接收方的 ZIP。包内包含 UTF-8 申报数据、商品行 CSV、冻结清单中的原件及逐文件 SHA-256。申报 JSON 保留编码原文，电子表格导入应将编码列指定为文本。导出排除内部建议、调整及审批记录。经办人在机构认可的渠道提交后，记录实际时间、传输编号与凭据。手动登记不会代替外部传输。

| 收到的证据 | 对作业的影响 |
| --- | --- |
| 已递交、代理收件、系统登记 | 沿用本版内容，等待主管机关决定 |
| 正式受理 | 关联主管机关编号，尚不允许放行 |
| 补料、查验、撤销申请 | 暂停交付，保留补料原件和回复，等待新决定 |
| 明确同意放行 | 独立复核后允许相应货物节点，仍跟进最终清关 |
| 明确完成清关 | 独立复核后允许结案，未另发放行消息时须核实同时放行的依据 |
| 退回或更正 | 暂停，复核后回到申报底稿重新办理，保留官方编号、前版和税单核查事项 |
| 确认撤销 | 暂停，复核后终止该申报，强制规则继续生效 |

回执按实际发生时间顺次核验，消息编号在该交接内不可重复采用。同一公司、机构及同类事件的消息编号也不可重复采用。系统不按到达顺序自动覆盖乱序结果。新查验与补料通知可打断尚待核实的决定，复核不通过不会自行恢复旧的许可。单票上的「已放行」属于物流节点，不会代替最终清关。实物交付前另需通过货项覆盖、合规状态和实际放行时间检查。
