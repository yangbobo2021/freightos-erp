<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 英国 CDS 接口

## 配置与实际边界

接口版本范围以 [HMRC 开发者中心](https://developer.service.hmrc.gov.uk/api-documentation/docs/api/service/customs-declarations/1.0) 为准。当前策略在培训公司允许 1.0 或 2.0 沙箱，在正式公司只准备生产版 1.0。不得将培训回执用于正式业务。正式使用前由英国关务核实当期授权、适用申报类别、业务规则和生产接入。结构检查不会替代主管机关决定。

部署人员从 [HMRC 已固定版本的公共目录](https://github.com/hmrc/customs-declarations/tree/aa1e57b0c28c4a547c3d7f62e529e28f52de06bd/public/api/conf) 安装所需的 XML 模式。命令每个文件按 SHA-256 验证，避免将未知版本误用到历史合同。缓存位于运行目录的 `.local/cds`。移除 `--install` 后只校验本地副本。变更上游版本时复核代码差异和规则，再更换摘要并重启服务。

```sh
.venv/bin/python manage.py cds_schemas --version-cds 1.0 --install
.venv/bin/python manage.py cds_schemas --version-cds 2.0 --install
.venv/bin/python manage.py test ops.tests.test_cds
```

无官方文件时产品拒绝送审，离线流程测试只替代 XSD 调用。验收接口前先执行两次安装校验并保留相同运行目录。正式连接还需用户的 HMRC 业务授权与准入。

## 初次申报

1. 在[地区规则](borders.md)选择 GB、进口或出口，交接方式选「授权接口」。核实报文使用的功能字段 LRN、DECL、ADDITIONAL、LOCATION、FILER、PARTY。申报编号可作为 LRN 的预填值，同一工作空间和环境内避免重复。主体与地点须按实际申报角色补充，特别核实代理关系。
2. 逐行核对八位或十位商品编码、四位本次及前次程序、三位附加程序组合和单证参考。附加程序用逗号、空格或斜线分隔。每份单证填四位代码、空格、实际索引，多个用分号分隔。参考 [HMRC 进口货物识别规则](https://www.gov.uk/government/publications/cds-uk-trade-tariff-volume-3-import-declaration-completion-guide/group-6-goods-identification) 与[出口填制指引](https://www.gov.uk/government/publications/uk-trade-tariff-cds-volume-3-export-declaration-completion-guide)。
3. 交接复核通过后可下载草稿，亦可在「英国 CDS 报文」按申报起草。在专业人员补齐适用的机构、当事人、文件、运输、包装、监管、计税、担保等信息后，载入 UTF-8 XML 送审。仅检查本系统支持的初次申报数据形态。每一核准发票行对应一个申报行和一个包装数量，支持一票多发票。汇总申报行、缺少核对字段的简化申报、已有外部受理号的更正等形态需按相应授权渠道单独办理。
4. 本地 XSD 校验通过后再比对双方身份、贸易条款、地点、币种金额、行数、归类、原产地、程序码、单证索引、件数和重量。核对结果不代表额外 XML 字段已经按法规审查。复核人下载原文，确认完整内容和委托权限后独立批准。保存及批准不产生对外网络请求。
## 授权传输

传输使用 [HMRC 初次申报接口](https://developer.service.hmrc.gov.uk/guides/customs-declarations-end-to-end-service-guide/documentation/submitting-import-and-export-customs-declarations.html) 和[固定版调用契约](https://github.com/hmrc/customs-declarations/blob/aa1e57b0c28c4a547c3d7f62e529e28f52de06bd/public/api/conf/1.0/application.yaml)，通过 `write:customs-declaration` 用户授权。运维服务需独立配置应用注册、用户同意和凭证轮换。部署服务从获授权的运行环境读取 `PORTFOLD_CDS_WORKSPACE`、`PORTFOLD_CDS_FILER`、`PORTFOLD_CDS_ENVIRONMENT` 及短期 `PORTFOLD_CDS_ACCESS_TOKEN`。适用的 CSP 模式设置 `PORTFOLD_CDS_CSP=1` 以传递本票申报人识别。凭证不得进入数据库、命令行参数或仓库。

以下命令只在本地核对。将参数替换为上一步批准的报文及获权账号。仅限具有签发权限并确认实际递交时追加 `--send`。正式发送还要求生产部署和 production 环境。沙箱只接收培训公司报文。授权范围必须与公司和申报人相符。

```sh
.venv/bin/python manage.py send_cds --workspace ID --actor USER --environment sandbox --number MESSAGE --sha256 DIGEST
```

| 情况 | 应对 |
| --- | --- |
| 发出前 | 在公司事务中验证当前审批、来源、XML 和环境，并写入发送中状态 |
| 收到 202 与有效的 X-Conversation-ID | 记录递交凭据，等待后续业务通知 |
| 明确的格式或权限拒收 | 原交接仍是待递交状态。经核实和修正后重新送审 |
| 超时、转向、未知结果、202 缺会话号 | 保持是否已递交的疑问。先向渠道核实，不盲目重试 |
| 中断超过十分钟或结果待核实 | 主管在报文详情登记外部查询结果，核实已收件则填会话号，明确未收件方能重新制单 |

只有一份获批报文可占用对应交接。发送进程在等待网络答复时释放公司事务。若收到答复时底稿已变，仍登记收到的凭据并提醒关务核实。HTTP 传输测试使用本地契约替身，外部环境授权和实际提交仍需真实联调。
## 通知收件箱

[HMRC 拉取接口](https://developer.service.hmrc.gov.uk/api-documentation/docs/api/service/api-notification-pull/1.0) 使用应用授权，与发送方的用户授权分开。获权运行环境须配置对应应用的 `PORTFOLD_CDS_PULL_TOKEN`，并继续核对相同的公司、申报人及环境。下列操作将按指定报文的会话号读取通知。首次读取会使未读通知进入远端已读队列，系统先保存编号，再读取文件。重试按同一会话同时核对未读和已读队列，避免重复处理。参考[清单及正文格式](https://github.com/hmrc/api-notification-pull/blob/main/public/api/conf/1.0/application.yaml)。

```sh
.venv/bin/python manage.py pull_cds --workspace ID --actor USER --number MESSAGE --environment sandbox --limit 50
```

也可在「CDS 回执收件箱」按已提交报文导入正式通知原文。系统按[官方通知类型](https://developer.service.hmrc.gov.uk/guides/customs-declarations-end-to-end-service-guide/documentation/notifications.html)解释响应体中的 FunctionCode。文件名只作参考。原文、哈希、受理号、签发时间、版本、字段指针与每次人工判断一并保留。每份原文可以有多条决定，依时间顺序逐项办理。未读、异常和未核验通知会暂停交付。

操作人员核对原件、渠道和外部决定后再确认。03 可能是附加消息被拒，须确认是否针对初次申报。07 需另行核实变更内容。08 和 09 对应货物放行与清关，09 可同时明确放行。放行类决定须在申报交接中由另一位主管核实。税费和离境提示保留经办记录，不能代替实际税单或收款。异常及重复资料由另一位主管根据正式查询结果专项处理。

## 重现资料检查

在本地准备 [HMRC 样例目录](https://github.com/hmrc/customs-declarations/tree/aa1e57b0c28c4a547c3d7f62e529e28f52de06bd/public/api/conf/1.0/examples/annotated_XML_samples) 的目标样例。下列命令只读本地文件。简化样例可能省略命名空间，只核对通知字段。正式通知必须通过 XSD 和本票校验。GitHub 的 SQLite 作业安装了固定版官方模式，PostgreSQL 作业另行验证无本地模式的测试路径。

```sh
.venv/bin/python manage.py check_cds_examples --root PATH_TO_ANNOTATED_SAMPLES
.venv/bin/python manage.py test ops.tests.test_cds ops.tests.test_cds_gateway ops.tests.test_cds_notices
```
