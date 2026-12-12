<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 手持作业与仓储设备

## 从现场回到库存

1. 主管在「设备和手持通道」登记通道、仓库、单次重量上限与应答时限。每个通道代码在公司内唯一。仓库先核对货位容量、有效库存与合同。可为手持操作员分配「搬运员」专岗。
2. 在「搬运指令」选择通道、现场人员、源库存、目标位、件量和完成期限。有标签时填整托所有批次的数量合计，逐行另列单位。系统同时预留实物与目标货位。核对单可打印内部 Code 128。
3. 手持作业由指定执行人依次扫描指令号、原位、整托或库存码、目标位，核实数量并填写依据。支持键盘式扫描枪，回车切到下一字段。浏览器提供 [BarcodeDetector](https://developer.mozilla.org/en-US/docs/Web/API/BarcodeDetector) 和相机能力时可点取景图标。一次识别一个码，离开页面、移走焦点、45 秒超时或识别完成会关闭取景。相机图像仅在本机处理。读码器若无法保留 GS1 标识前缀或分隔符，请使用支持该配置的扫描枪或核对后手工输入。
4. 设备作业先生成指令，按原版本交接给设备集成方。登记接收、完成等原始回执及来源凭据。到位回执匹配后等待指定执行人现场扫描。设备拒收、失败、超时或回报不符时保留预留。设备未响应时由现场发起超时异常。需要未参与派单、派发、执行与报告的主管独立查验，在确认设备已停止执行旧指令、实物仍在原位后重派或撤单。已移动则按实扫结果核实。另有质量冻结或效期异常时须同时处理库存限制。
5. 只在现场确认并通过当前库存校验后，系统将源位扣减、目标入位和预留释放一起提交。搬运岗只能读取本人分派的任务，无权浏览仓库、下载通道文件或看到客户账目。

## 文件交接约定 1.0

当前实现供指定操作员与设备集成方离线交接。系统不直接驱动机械设备。需在现场确认控制器协议、消息来源、设备时钟、重复派发防护、现场停机流程和实物盘点结果后才能用于该设备。

- 生成指令后可下载同一份 JSON。`command` 是本次派发的 UUID，`job` 是任务号，`attempt` 从 1 递增。`issued`、`due`、`ack_by` 含时区。`items` 逐行保留库存号、SKU、批号、序列号、单位、数量。按原样回传 `digest` 以关联本次内容，来源核实另由交接双方负责。
- 每份回执须精确包含原指令的 `version`、`command`、`job`、`attempt`、`channel`、`digest` 以及唯一 `message`、带偏移时间 `at`、`status`。除整数 `attempt` 外均为字符串。`message` 用 ASCII 字母、数字、点、下划线或短横线，至多 100 位。必须先 `accepted` 或 `rejected`，仅已接收可报 `completed`。在待应答或已接收时均可报 `failed`。
- 仅 `completed` 再传 `source`、`target`、`quantity` 和 `label`，前 3 项与原指令逐字比较。`label` 为整托的 `plate`，散件为 `items[0].stock`。重复消息编号不会触发再次搬移。相同的 HTTP 请求键及内容重试返回原结果。原指令到达应答期限后收到的接收回执需核实。重派形成新的 UUID，保留原尝试与回执。

## 观察事件

完成整托任务时，系统记录企业已分配的 SSCC、仓库 GLN 和货位扩展。三者齐备才允许从任务导出 [EPCIS 2.0.1](https://ref.gs1.org/standards/epcis/2.0.1/artefacts) 的 ObjectEvent。范围限 OBSERVE、storing、现场核实时刻和仓库时区。物流单元与观察点采用 [GS1 Digital Link](https://ref.gs1.org/standards/digital-link/uri-syntax/) 形式，详见 [GS1 使用指南](https://ref.gs1.org/guidelines/epcis-cbv/2.0.0/)。校验位和 JSON Schema 无法证明编码归属或伙伴系统已接收。按实际站点分配登记，禁止直接使用测试编码。

在仓库根目录安装开发依赖后运行以下验证。CI 在 SQLite 作业中执行同样校验。测试先比较固定 SHA-256 再加载外部结构。

```sh
mkdir -p .local/research
curl --fail --location --retry 3 --max-time 60 https://ref.gs1.org/standards/epcis/2.0.1/epcis-json-schema.json -o .local/research/epcis.json
.venv/bin/python manage.py test --settings=portfold.test_settings ops.tests.test_equipment
```
