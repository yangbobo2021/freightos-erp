<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 英国 NCTS 第六阶段 XML 交接

本文与[转关和担保](transit.md)配套。实现按 [HMRC 消息目录](https://developer.service.hmrc.gov.uk/guides/ctc-traders-tis/documentation/messageoverview.html)、[消息流程](https://developer.service.hmrc.gov.uk/guides/ctc-traders-tis/documentation/process_flows.html)、[代码表目录](https://developer.service.hmrc.gov.uk/guides/ctc-traders-tis/documentation/code_lists.html)及[官方结构包](https://github.com/hmrc/transit-movements-validator/tree/c0087ec512524cc7306e4a09620e57248fa21a58/conf/v3_0/xsd)核查指定消息。具体接入要求应查阅 [HMRC CTC Traders 接口资料](https://developer.service.hmrc.gov.uk/api-documentation/docs/api/service/common-transit-convention-traders/3.0)。

## 安装和复查

```sh
.venv/bin/python manage.py ncts_schemas --install
.venv/bin/python manage.py ncts_schemas
.venv/bin/python manage.py test ops.tests.test_ncts ops.tests.test_transit
```

安装命令只下载固定版本的公开规范，校验 SHA-256 后再写入本地目录。当前支持 60.4.16，包内 39 个 XSD。lxml 从已核实的本地包解析引用并编译 33 个消息入口。仅运行校验时不联网。未安装时禁止核准通信或接收、生成消息。应用的业务核验只覆盖下列交接。XML 结构通过仍须检查专业业务规则、时限、证件和当前代码表。

## 关务办理

1. 先在转关业务登记 NCTS 主体与适用担保，经另一位主管核准占用。登录「NCTS 过境通信」，按实际协议登记双方报文标识、目的地交易方、时区及可选简化程序许可。核准后，适用的机关决定由关联回执驱动。
2. 在正式授权的申报系统中完成启运申报。港序保存实际递交的号和凭据。消息包含访问码时禁止导入，任何操作备注中也不要填入访问码。
3. 在通信记录中导入 UTF-8 XML 并提供实际事件时间、收到时间和独立证据。系统核对结构、消息方向、登记号、主体、关区与重复值。需要主管核验后才能入转关事件簿。复核失败保留原文、摘要与处理决定。
4. 发运后按实际情况准备 IE007。支持 UN/LOCODE、关区和授权号三种位置标识，对照[过境公约资料](https://eur-lex.europa.eu/eli/convention/1987/415/2025-02-01/eng)确认取值。主管复核后下载 XML，授权系统实际交接成功后再记录回执。
5. IE043 经复核后按票核卸。全票无差异的已核卸货物可制作 IE044，复核后交接。发生差异时由授权系统办理逐项申报，核实受影响的货项并妥善保留处置和递交凭证。
6. 核对目的地放行与核销。审批后的消息与运输和担保记录联查。目的地放行、启运许可各自需要独立核实。未审回执将阻止相关交付和担保结算。对已结案业务的追补须另行与关务核实。

| 报文 | 本地处理 |
|---|---|
| IE928 | 记录技术接收。有 MRN 时核对 MRN，否则要求回应与递交标识对应。 |
| IE028 | 核对 LRN，关联主管机关分配的 MRN。 |
| IE029 | 对照申报类型、关区、单个 GRN、币种、占用额度与毛重后进入启运许可复核。 |
| IE007、IE044 | 从本地已核实业务生成指定情形的抵达通知或卸货报告。 |
| IE043 | 核实目的地交易方、实际关区和卸货许可。 |
| IE025 | 按 [CL164 第 102 页](https://www.bmf.gv.at/dam/jcr%3Af335ebae-a6e9-406b-b1d0-4a89cbeac03d/Codelisten_NCTS_CSRD2.pdf#page=102) 识别范围。仅代码 1 且无分项限制明细可进入整票许可复核，其他结果均转待核查。 |
| IE045 | 登记核销通知，实际担保释放和追偿另办。 |
| IE051 | 未获准启运。 |
| IE009、019、022、035、055、056、057、060、182 | 暂停或转异常核查，保留来源和相关说明。 |

当前是可验证的文件交接流程。没有代管访问码，没有实际发出 NCTS 消息。IE015 申报、担保资料含访问码、多个担保合用、部分放行后的拆分作业、差异申报明细、海关联调和正式授权仍需外部流程。CI 在 SQLite 路径安装规范并使用合成数据做真实结构校验，其他路径缺少包时使用替代校验测试作业逻辑，并跳过要求官方包的测试。
