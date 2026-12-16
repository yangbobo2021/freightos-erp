<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 如何复核助手的质量和实际成效

主管或审计人员可从「智能作业台 → AI 质量与成效」查看当前机构的记录。
右上角选择机构当地日期，最长 366 天。训练空间会单独标识。
数据以查询时的状态为准，期间结束后补录的结算或评价会改变相应结果。

## 先看分母

- **建议与结果**按提出方案日取数，和经营分析的建议成效共用逐版记录。
  一份委托可有多版方案。只在有明确推荐且已处理的版本中计算采纳率，改选和拒绝也进分母。
  成交看该版本产生的报价，准时到达要求有承诺日和实际到达，核销要求该票有有效费用。点「逐版核对」查看依据。
- **人工投入**按实际办理日取数。进入单票的「业务结果 → 人工投入」选择环节，填写有效工作分钟、依据和是否使用助手。
  先核对预览再确认。等待、模型运行和页面打开时长不计。作废保留原记录和原因，更正后另报。
  票均分钟用有效人工分钟总和除以有填报的不同票数。无记录显示为未知。助手参与的分钟仍是人工时间。
- **操作**按预览发起日和来源区分已执行、取消预览、未执行及其中已过期的数量。
  已执行意味着业务事务提交，是否符合预期需要对照凭据与复核。问答和操作确认分开记录。
- **调用**按请求日、请求型号和实际返回型号分组。可从「调用凭据」逐次核对状态。
  耗时包含本地传输和响应检查，按有观测值的请求取最近秩 P50 和 P95。
  降级计数来自保存的回答，按次调用和按条回答的分母不同。

## 用量和成本估算

模型接口取[响应中的型号、用量及缓存明细](https://developers.openai.com/api/reference/resources/responses/methods/retrieve)。
用量记录只取计量字段，不保存请求正文、返回内容或服务密钥。部署方可按实际合同设置
`PORTFOLD_MODEL_TARIFFS`，以实际返回型号为键，每百万 token 计价。下例用的是虚构测试费率。

```json
{"test-response-v1":{"currency":"USD","edition":"2026Q4","input":"1.5","cached":"0.15","output":"4"}}
```

估算金额为未命中缓存输入、缓存命中输入和输出分别乘单价，求和后除以一百万。
每笔记录保留当时的费率及版本，报表按币种和版本分列。缺少有效用量、缓存明细、费率、额外缓存写入定价或特殊服务级别定价时保留未知。
估算不能替代供应商对账单。没有实际客户运行样本时不能从合成数据推断准确率、人工节省或投入回报。

## 换模型或修改规则后怎样比较

项目目录下执行以下命令。每份报告使用新文件名。日常回归会启动独立测试数据库，无需客户资料、联网或服务密钥。

```sh
.venv/bin/python scripts/evaluate_forwarding.py --report .local/before.json
.venv/bin/python scripts/evaluate_forwarding.py --report .local/after.json --compare .local/before.json
```

用例版本和预期见 [合成样本](../ops/tests/benchmark.py) 与 [业务路径](../ops/tests/test_ai_evaluation.py)。
每项保存独立标签、实际判断和通过、失败或未观察到的状态，保留提交和工作区是否有修改。
不同样本或线上验证范围不可直接比较。比较会列出所有状态变化，原来通过、现在失败或缺测的项算作回退。
报告缺测、执行错误或未通过时命令返回非零值。持续集成发布的 `forwarding-evidence/quality.json` 只跑离线用例。

| 来源 | 测量内容 | 限制 |
| --- | --- | --- |
| local | 委托和单证字段、额外字段、冲突、误报和漏报、授权组合查询、比价、执行和拒绝、采纳、成交与工时 | 运行真实业务服务和隔离数据库，使用虚构数据 |
| simulated | 模拟模型回包中的错值、无依据值、合计与明细、字段建议与人工更正、超时降级和用量 | 只检验系统处理，不给模型准确率计分 |
| provider | 经授权调用指定模型对六段合成文本逐一标注，核对预期字段和来源 | 仅在指定模型时运行，失败保留缺测，计量与返回型号以实收为准 |

第二版样本共 140 项离线判断，其中 122 项使用本地处理，18 项使用模拟模型响应。新增的组合查询在同批业务中放入恰好等于门槛的重量、不同目的地、有无签收证明、其他运输方向和不同币种的应收应付。字段建议场景核对字段范围、未知字段、错误单位、是否等待人工复核以及再次提问后的真实执行。运行前请先核对版本，第一版的 128 项不能和第二版直接比较。

风险逐字段判断，真阳性 TP、真阴性 TN、误报 FP 和漏报 FN 分列。
七个单证场景各检查八个字段，不能把 56 次字段判断解释成 56 张真实单证。误执行另看本应不写的场景中有多少次产生了业务变更。
采纳、报价、工时和结算样本只用于核对统计口径。真实成效须回到机构看板核对。

获准使用外部服务并确认费用后，维护者可为评估进程单独配置凭据。OpenAI 使用 `PORTFOLD_OPENAI_API_KEY_FILE` 和 `--live-model MODEL_ID`。智谱使用 `PORTFOLD_AI_PROVIDER=bigmodel`、`PORTFOLD_GLM_API_KEY_FILE` 和 `--live-model glm-5.3-flash`。后者要求标准 API，工具不会自动取用[本机助手](assistant.md)的测试配置。

本评估只有显式指定 `--live-model` 才发起付费请求，载荷限于仓库内六段合成文字和字段提取说明，不读取客户资料。此项需单独授权，助手的连接检查和两句问答联调均不触发这六次请求。
使用相同的参数选择范围生成新旧型号两份报告，第二次带上第一次的 `--compare` 路径。
比较时按 `provider_attempts` 核对逐项耗时、实际型号、用量和有依据的费用，单次运行不能证明通用表现。

## 浏览器复测

基础版持续集成在完整浏览器检查后，按智谱标准接口的请求与响应格式分组重跑首次对话、业务说明、组合查询、单证复核和[海空进出口四条流程](native-acceptance.md)。最后在未配置模型的环境核对首次引导、连续查询和状态解释。每组使用独立的临时数据库和测试账号，避免不同场景的密集提问共用同一账号的限额。所有组均保留应用限流，使用当前数据模型建库并在进程内模拟外部服务，不读取本机测试凭据，不增加基本目标的样本分母。

准备前端构建和浏览器依赖后，可在仓库目录运行以下命令。

```sh
PORTFOLD_BROWSER_PROVIDER=bigmodel PORTFOLD_BROWSER_QUICK=1 npm --prefix web run e2e -- tests/dialogue.spec.ts
PORTFOLD_BROWSER_PROVIDER=bigmodel PORTFOLD_BROWSER_QUICK=1 npm --prefix web run e2e -- tests/guidance.spec.ts
PORTFOLD_BROWSER_PROVIDER=bigmodel PORTFOLD_BROWSER_QUICK=1 npm --prefix web run e2e -- tests/explore.spec.ts tests/provenance.spec.ts tests/native.spec.ts
PORTFOLD_BROWSER_PROVIDER=none PORTFOLD_BROWSER_QUICK=1 npm --prefix web run e2e -- tests/dialogue.spec.ts tests/guidance.spec.ts -g "An unconnected assistant|Business definitions"
```
