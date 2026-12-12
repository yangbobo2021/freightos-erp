<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 全球物流业务能力对照

本项目以公开的客户业务结果确定目标，使用独立实现。公开产品页描述的能力不能证明私有接口、区域认证或实际网络覆盖。下面每个业务域都需要自己的操作、交付记录和验收结果。此表定义承诺范围，实际证据随版本维护。

| 业务域和原始参考 | 应能在产品中完成的工作 | 需要独立核实的外部条件 |
| --- | --- | --- |
| [国际货代](https://www.cargowise.com/solutions/cargowise-forwarding/) | 海运、空运、公路、铁路、内河、联运。统一受理进出口、过境、第三国和境内业务。货物约束、报价、拼拆、单证、节点与计费联动。 | 承运人实时运价、时刻表、预订确认和定位覆盖 |
| [承运人连接](https://www.cargowise.com/solutions/cargowise-carrier/carrier-connectivity/)与[船代](https://www.cargowise.com/solutions/cargowise-carrier/liner-and-agency/) | 合约、舱位、配额、订舱、班次、分段交接、舱单、变更和运输凭据。 | 航空公司、班轮、代理和场站协议、回执与对账 |
| [关务](https://www.cargowise.com/solutions/cargowise-customs/)与[保税](https://www.cargowise.com/solutions/cargowise-customs/bonded-warehouse/) | 多国申报项目、货品归类资料、参与方审查、要求依据、监管核注、关税与状态回执。 | 每个辖区现行规则、清单许可、申报资格和主管机关接入测试 |
| [产品仓](https://www.cargowise.com/solutions/cargowise-warehouse/product-warehouse/)与[中转仓](https://www.cargowise.com/solutions/cargowise-warehouse/transit-warehouse/) | 库位、批号、包装、质检、上架、调拨、盘点、预占、拣包、越库和发运。 | 设备、标签、库内实测及当地监管条件 |
| [内陆运输](https://www.cargowise.com/solutions/cargowise-transport/)与[拖车调度](https://www.cargowise.com/landside/solutions/containers-by-road/drayage-tms/) | 自营和外包车辆、铁路设备、司机、运单、多站、交付与异常。 | 车载设备、司机终端、第三方调度网络 |
| [空箱优化](https://www.cargowise.com/solutions/cargowise-forwarding/container-transport-optimization/) | 箱源、还箱、场站事件、用箱费、可复用候选及双向授权凭据。 | 箱主许可、场站联机确认和实时空箱供应 |
| [跨境电商](https://www.cargowise.com/solutions/cargowise-ecommerce/)与[包裹](https://www.cargowise.com/solutions/cargowise-parcel/) | 订单、配货、运费比选、面单与袋包、追踪、签收和退货。 | 商城、快递商专用面单、支付和末端网络 |
| [企业工具](https://www.cargowise.com/solutions/cargowise-enterprise/) | 公司和分支、岗位、销售机会、员工、服务工单、自动化、往来、总账、利润与报告。 | 当地税务和电子发票、银行对接、独立财务复核 |
| [客户协作](https://www.cargowise.com/solutions/cargowise-neo/) | 按客户隔离订单、报价、运输、申报、账单、文件、跟踪、反馈及自助请求。 | 客户授权、域名、可用性与实际客户验收 |
| [跨域自动化](https://www.cargowise.com/cargowise-mega-features/) | 在具备岗位权限的记录上提取、比较、提示、准备行动并保留依据。 | 模型服务、资料传输授权、第三方回执与运行成本 |

## 核验原则

- 内置流程需要真实落库、撤销或更正、权限、输入校验和异常测试。
- 可交换数据与已联通伙伴分别登记。同一接口的测试回执不能代表其他承运人、其他国家或正式生产网络。
- 国别可选不代表当地法规已适配。费用和申报的例子仅用于程序验收，税率、分类依据与规则由所属组织审核。
- 仓库版本、测试记录与外部接入清单共同决定可宣称的交付范围。缺少原件或实地证据的项保持未验证。
