<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 全球物流业务能力对照

本项目以公开的客户业务结果确定目标，使用独立实现。公开产品页描述的能力不能证明私有接口、区域认证或实际网络覆盖。[货代业务边界](scope.md)区分基本能力、独立扩展与外部条件。下表用于查漏，当前版本的实际交付按范围单独核对。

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

## 从实际目标开始核查

[交付核对表](capabilities.md) 的前缀 G 单列货代的基本责任。前缀 N 和 A 分别对应智能作业与航空场景。按 [航空业务](https://www.cargowise.com/solutions/cargowise-forwarding/air/) 和 [承运网络](https://www.cargowise.com/solutions/cargowise-carrier/carrier-connectivity/) 的公开范围，航空应分别跟踪计费重、航班、配载、主分运单、分批中转和异常。联网、运单格式及各机场的验收单列。E、K、L 补充客户履约、企业和陆侧结果。

标记 F 的行用 [货代](https://www.cargowise.com/cargowise-value-pack/features-and-modules-freight-forwarding/)、[关务](https://www.cargowise.com/cargowise-value-pack/features-and-modules-customs-clearance-pack/)、[合同仓](https://www.cargowise.com/cargowise-value-pack/features-and-modules-contract-warehouse-pack/) 和 [陆运](https://www.cargowise.com/cargowise-value-pack/features-and-modules-land-transport-pack/) 的公开范围查漏。保留来源表格号、数据行序号与规范化文本摘要，归并重复行和脚注差异。来源写明服务面向哪些对象时，变动也会在复核时提示。培训、托管、付费数据和服务目标需要独立评价。清单只作核查依据，产品中的交互围绕当下需要做的决定设计。

- 在 [业务结果表](scope/outcomes.csv) 中为每项结果指定负责岗位，登记场景或判据。公开清单缺少的用户问题另立编号。
- 每次修改后运行 `python scripts/reference_scope.py --render`。CI 只使用随代码提交的范围，验证行数、映射、独立项、测试引用和页面一致性。通过检查说明索引有效。
- 发布复查时运行 `python scripts/reference_scope.py --compare`。只向四个公开页面发出读取请求，不上传业务数据。遇到变化先查明实际含义和影响，更新映射与场景，不自动跳过。
- [场景索引](scope/evidence.csv) 每条指向代码里的一个可执行场景，可能只涉及目标的某个环节。用相同提交下的业务测试结果判断该环节。跨组织、跨境和外部生产场景还需要真实的双方证据。
- [来源复核](../ops/tests/test_benchmark.py)独立保留各表的位置、名称与内容摘要和业务映射的合计指纹。即使只改动了某条来源的业务归属，复核也能发现。收到页面更新要查清首个变化位置、实际新增和移除的行，复核职责和场景后再更新指纹。可以使用 `--from-dir /path/to/pages` 在本地复查已保存的 `forward.html`、`customs.html`、`warehouse.html`、`land.html`。原始页面留在受控目录。
- 全量交付核验使用 `python scripts/reference_scope.py --release --confirmations /path/to/review.csv`。独立复核记录保存在仓库外，包含 `id,revision,outcome,reviewer,evidence`。分别列明目标、完整提交号、核验结论、责任人和受控证据位置。在干净工作树执行，提交号从核对开始到结束需保持一致。一个目标只接收一份责任人与证据位置都完整的 `verified` 记录。重复或冲突的结论需先复核。加入 `--gaps` 可以列出所有缺少场景或未通过的项目。该命令检查记录完整性，原件和资质仍由责任方查验。
- 公开资料以外的产品细节、当地开通范围与授权信息可能变化。任何一个业务场景跑通都不推导为全部国家或承运人的正式接入。

## 操作原则

每项智能作业从业务目标出发。新邮件、变更回执或仓内差异都是可核实的事件。系统应先找出受影响的订单、已做出的承诺和阻止下一步的条件，比较可行方案，向合适岗位列出证据、预计影响和待补资料。审批时重查权限、业务版本和约束。动作执行后须能回到实际业务单据，新的事实会改变建议。人工纠正只能在授权企业、客户及适用条件内使用。

核对时将常规作业、拒绝、重复提交、更正、并发和未授权访问列为不同情境。按角色、货物、国家和进出口方向交叉测试，对重要业务组合保留端到端路径。涉及申报、承运、资金和通知时，区分草稿、人工登记凭据、已验证回执与实际外部确认。

机场查询使用随依赖锁定的 [airportsdata](https://pypi.org/project/airportsdata/) 参考资料，并显示当地时区。港序将国家前缀和机场三字码拼成内部地点标识，不以此声称符合其他地点目录。实务中须按订舱渠道核对。航空电子单据与跨组织记录的接口验收参照 [IATA e-freight](https://www.iata.org/en/programs/cargo/e/efreight/) 和 [ONE Record](https://www.iata.org/en/programs/cargo/e/one-record/) 对应的实际伙伴版本。

### 库存与中转仓的进一步核对

参考 [CargoWise 商品仓](https://www.cargowise.com/solutions/cargowise-warehouse/product-warehouse/) 和 [中转仓](https://www.cargowise.com/solutions/cargowise-warehouse/transit-warehouse/) 的公开业务说明，单独列入 W 组。前者聚焦货主商品、库位策略、波次和计费，后者聚焦运单、包件识别、拼拆与接续装运。场内硬件验收独立记录。召回覆盖、库存复算和人工修正反馈等属于本产品自主提出的验收要求。
