<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 装运与抵达前舱单

港序把关务的报送责任和运输的实物节点连在一起。申报地、进出境方向与集运起讫地对应。进口业务以目的地为准，出口以起运地为准。转运、途经或先经其他门户入境时，需要单独核实实际行程的申报要求。这里没有自动推断所有途经国的能力。

## 由关务与主管共同设定规则

在报关与归类中打开「舱单报送规则」。按法域、流向与方式检索以下参考，登记实际的受理机构、渠道、办理地时区、适用期、提前分钟数和发运前、启运前或抵达前的核验点。装运和抵达各有要求时分别开规则。换版沿用同一个规则代码。启用前需要另一名有权限的主管复核。强制规则自适用日起持续拦截，超过核定期限仍需换版或办理停用。

| 入口 | 业务人员复核的材料 |
|---|---|
| 欧盟 | [ICS2](https://taxation-customs.ec.europa.eu/customs/customs-security/import-control-system-2_en) 和 [ENS 分报说明](https://taxation-customs.ec.europa.eu/customs/customs-security/import-control-system-2/faq_en)。应用仅为空运和海运开放此参考下的分报选项。 |
| 美国 | [CBP ACAS 实施资料](https://www.cbp.gov/sites/default/files/2025-07/ACAS%20IG%20v2.3.4.3%20%28508%29.pdf)。限空运参考，其他渠道另建本地规则。 |
| 加拿大 | [货代预报与分单结束消息](https://www.cbsa-asfc.gc.ca/publications/dm-md/d3/d3-3-1-eng.html)。核实分单范围和结束顺序。 |
| 英国 | [入境安全申报](https://www.gov.uk/guidance/safety-and-security-declarations/safety-and-security-import-requirements-entry-summary-declarations)。核实经营主体、地区和适用运输方式。 |
| 中国 | [海关政务服务舱单指南](https://online.customs.gov.cn/static/pages/guides/000629018002/000629018002.html)。按实际进出境要求核对。 |
| 澳大利亚 | [ABF 货物报送责任](https://www.abf.gov.au/importing-exporting-and-manufacturing/cargo-reporting-and-transhipped-goods/cargo-reports/cargo-reporter-obligations)。核对身份和申报分工。 |
| 日本 | [日本海关海运预报资料](https://www.customs.go.jp/english/summary/advance5/index.htm)。按航次核对适用条件。 |
| 新西兰 | [TSW 技术资料](https://www.customs.govt.nz/business/trade-single-window-tsw/resource-material/technical-reference-documents)。核对当前消息及办理途径。 |

未设置的规则不会主动拦截。规则仅覆盖明确配置的企业流程。必须由关务确定适用法及现行时限。

## 从主单开始核对

1. 在「装运与抵达前舱单」选择集运主单与预计时刻。系统按每个已启用的规则分别计算截止时间。主单件数、毛重初值来自单票。核对承运人实际资料，再确定申报人、外部标识、报送参考号及机关代码。
2. 使用「匹配分票」。可以直接从单票整理，也可以上传合作方的 UTF-8 CSV。表头须为 `master,bill,reference,packages,gross,shipper,consignee`。含 1 到 500 行，毛重用千克，主分单号按文本保留前导零。直单的两处单号相同。
3. 匹配先保留单号、参考号相符的组合，再按件数、毛重和双方名称相似度排序，逐一占用。核对行从 1 开始，0 表示未匹配。出现缺失、重复、异常或改配时，核实后录入调整依据。采用行仅保存核对关系，不能改写单票。系统保留每版核对行、选择结果和来源摘要。
4. 补齐责任与联系信息，送审前检查主单合计、分票覆盖、空运主单号与航空档案件重。按规则检查地址和逐项归类编码。不同于送审人与最后编辑人的主管复核通过后，可下载分工对应的 JSON。分单包不含其他分单的信息，主单分报包列出关联申报索引。
5. 经适用的外部系统递交，再逐份登记实际时间、消息编号、凭据和外部受理号。逾期、补料需提供说明。结束消息须先核齐主分单递交记录。所有肯定回执齐全后，由没有登记本版消息的主管核对实际允许作业的时间和依据。
6. 在收运、装船、启运、抵达、放货等相关节点重新核对单货、航班和消息。后续暂停通知会撤销可作业状态。调整后再次复核，历史版本保留。撤回和更正必须先核实外部处理证据。

JSON 是交接资料。各地接入仍需报文标准映射、测试资质、真实发送和官方应答联调。实际许可需由当局给出。缺少这些证据的市场不能按正式联网申报验收。
