<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 跨境包裹处理

在「报关与归类」中，关务和主管共同维护本公司的程序。一个运输单票对应一批包裹，一个包裹可以有多行商品。第一次核对从「跨境包裹批量申报」的「导入并分流」开始。

## 先核定办理资格

参考入口包括 [英国 BIRDS](https://www.gov.uk/guidance/technical-handbook-on-bulk-import-reduced-data-set-birds/eligibility-criteria-for-birds)、[加拿大 CLVS](https://cbsa-asfc.gc.ca/publications/dm-md/d17/d17-4-0-eng.html)、[澳大利亚进口申报](https://www.abf.gov.au/importing-exporting-and-manufacturing/importing/how-to-import/import-declaration)、[新西兰费用资料](https://www.customs.govt.nz/business/goods-levies/goods-levies-2026-changes) 和 [欧盟低值进口资料](https://taxation-customs.ec.europa.eu/news/guidance-and-legal-text-temporary-flat-fee-low-value-imports-which-will-apply-until-1-july-2028-2026-06-08_en)。应逐项确认当前渠道、经营许可、商品资格、限制、估价口径、币种、合并范围、适用日期与税款承担。[美国 CBP 发布的暂停说明](https://www.cbp.gov/sites/default/files/2025-08/factsheet_suspension_of_duty-free_de_minimis_treatment.pdf)涉及原有低值免税安排，内置美国入口仅作全常规申报核对。

产品不会根据申报价自行推定免税。请用核实过的申报价值和当前规则。内置渠道仅辅助准备、核验、交接及回执登记。报文递交、税款申报、海关决定需经实际授权系统完成。单票另有强制报关、凭证、贸易合规或预报要求时，包裹核放不能替代这些要求。

## 准备商品清单

每次使用 UTF-8 CSV，最多 5,000 个货项及 4,500,000 字节。示例资料为虚构记录。

```csv
tracking,order,seller,buyer,recipient,address,tax_ref,item,description,origin,hs,units,gross,value,currency,control
PK12001,O123,S101,C213,Warehouse A,Example Road 9,T11,1,Printed guides,CN,490199,2,0.650,24.50,GBP,standard
PK12001,O123,S101,C213,Warehouse A,Example Road 9,T11,2,Printed guides,CN,490199,1,0.300,13.20,GBP,standard
PK12002,O123,S101,C213,Warehouse A,Example Road 9,T11,1,Printed guides,CN,490199,1,0.400,14.00,GBP,unknown
```

- 追踪号、订单、卖家、收件人标识、收件人、地址、税务凭证在同一包裹的每行重复。货项号在该包内唯一。商品代码和标识用文本列保留前导零。
- `units` 为项内商品数量，`gross` 为该行合计毛重公斤数，`value` 是经核实的整行申报金额。单票件数须与物理包裹数一致。跨币种须选用当期、当地、海关用途的有效汇率。折算按货项四舍五入后归并，提交前核实该口径的适用性。
- `control` 使用 `standard`、`excise`、`restricted`、`other` 或 `unknown`。除 `standard` 外的标签进入常规申报复核。零值、缺失要求、排除编码和超限项同样转常规。同组有异常的其他包裹一并复核。按卖家和订单或收件人归并时，已有相同分组的其他活动批次会使新包裹转常规。
- 系统从本公司相同法域与折算币种、截至适用日的最近 12,000 个已核放包裹中，按原产地和商品编码前六位分组。至少五包后才用单价中位数、绝对中位差及历史补料、暂停、驳回、改道记录提示复核。结果用于安排优先级。经办人可对整组追加转常规处理。审核人必须与经办人及所有手动调整人分开。
- 核定后按路径导出交接 JSON。仅在内部保存复核分析。原始清单、逐次回执按原文和 SHA-256 存档。CSV 可能包含外部文本，查看时按纯文本处理。

## 回执与更正

可以统一登记一条路径的待递交包裹，也可以逐包登记。混合消息按下列表头导入，每个追踪号每次仅有一行。时间须含 UTC 偏移。

```csv
tracking,action,reference,at,note
PK12001,filed,AGENT-1,2026-01-12T12:30:00+00:00,Full entry
PK12002,filed,AGENT-2,2026-01-12T12:31:00+00:00,Full entry
```

`sent` 表示批量路径递交，`filed` 表示常规递交，`registered` 表示受理，`query` 表示补料要求，`answered` 为已补充，`held` 为暂停，`refused` 为驳回，`diverted` 表示转常规，`released` 表示有放行回执。转常规后需重新登记递交。错误的编号、重复行、越序消息或不完整的时刻会使整份消息回滚。需更换整批原始清单时，先核实外部程序，由另一位主管撤销原批，保留依据后再建批。

全部包裹收到放行回执后，需要未登记本批回执的主管确认许可时刻，系统才允许相关交付操作。后续暂停或驳回将重开待办，历史许可仍可查。
