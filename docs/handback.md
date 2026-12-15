<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 按机构交还资料

交还一份机构的业务时，用部署主机上的 `handback`。它按一个工作空间的范围生成可独立核对、持续读取的 ZIP。多家分支即使共用一个账号，也要分别核实身份与授权、分别出包。切换部署或整体恢复另用[实例备份](recovery.md)，整库归档含其他机构数据，不能作为单家客户的交还包。

## 由运维人员准备

1. 通过部署方的审批渠道核实书面申请、机构名称、工作空间编号、该机构的有效管理员成员编号、范围和收件人。成员编号与登录账号编号是两个字段。命令核对数据库中的身份和状态，无法核实外部凭据的真伪。只有已获授权的部署人员能在主机执行。运维操作不会冒用管理员登录身份。
2. 选定受控目录并检查可用空间。交还内容包含受保护的财务数据、文件和来件，ZIP 本身未加密。使用受控加密存储和交付渠道。不要放到工作副本、公共网盘或网站目录。业务导入的原文、自由文本和文件内容按原样保留，需审核实际共享范围。
3. 使用与目标实例相同的部署配置。下面的机构和单号仅作示例，`DELIVERY` 指向已建立的私有交付目录。不要在授权依据中填写口令和个人资料。

```sh
.venv/bin/python manage.py handback \
  --workspace 18 --name '海滨货运' --admin 72 \
  --evidence '出口资料申请 TR-0061' --output "$DELIVERY/agency-18.zip"
```

- 命令在数据库事务中读取同一时点的数据。PostgreSQL 用可重复读事务，SQLite 建议在停写窗口执行。生成后复核内容，提交审计记录，再将文件发布到新路径。目录所在文件系统需支持硬链接。原件校验不一致、客户外键指向其他机构或文件名冲突时会停止。不会替换已存在的文件。
- 保存命令返回的交还编号、SHA-256、记录数、文件数、字节数，以及机构的签收证明。用独立可信渠道交付摘要。摘要可用于比对，不能独立证明发送人身份。机构审计中 `handback` 表示本次取数，`handback_ready` 表示内容已校验，`handback_failed` 表示已校验的临时文件未能发布。收到命令成功结果及对方签收前，不应将准备记录视为送达。
- 表内金额保留数据库小数位，原币种见各业务记录。机构时区见清单，时间戳采用 UTC，独立业务日期保留原日期。业务字段的含义和汇总规则可参阅[账单](billing.md)、[业务账](journal.md)、[分析](metrics.md)和[智能作业](intelligence.md)。

## 由接收方独立复核

从对应发布版本取得 [read_handback.py](../scripts/read_handback.py)。读取器只需要 Python 3.11 及以上版本的标准库。使用可信副本和单独收到的摘要，在受控设备上操作。下方 `DIGEST` 保存独立交付的 64 位十六进制摘要。每次调用都会先检查整包。示例中的 128 为原始单证记录编号。

```sh
python3 -I -S read_handback.py agency-18.zip --sha256 "$DIGEST"
python3 -I -S read_handback.py agency-18.zip --sha256 "$DIGEST" --list
python3 -I -S read_handback.py agency-18.zip --sha256 "$DIGEST" --table charge
python3 -I -S read_handback.py agency-18.zip --sha256 "$DIGEST" --table document --id 128
python3 -I -S read_handback.py agency-18.zip --sha256 "$DIGEST" \
  --table document --id 128 --original data --output received-128.bin
```

先根据单证记录核实文件类型与摘要，再决定如何单独查看原件。仅提取指定文件，输出目标必须是新文件。校验覆盖记录格式、所属机构、声明的外键、表行数、逐表和逐文件摘要、原件引用和归档完整性。关联复核使用临时 SQLite 索引，不需要接入运行中的实例。嵌套业务快照中的历史编号不一定是当前有效的外键。

## 结构与范围

| 位置 | 约定 |
| --- | --- |
| `manifest.json` | 格式版本、机构、取数时间、交还编号、审计编号、各表字段类型与关联、行数和校验和 |
| `records/*.jsonl` | 每行一个 UTF-8 JSON 对象，按记录编号排序。金额和其他定点数用字符串表示。二进制字段为文件路径、长度、摘要或空值 |
| `originals/表名/编号/字段.bin` | 按字节原样保留的文件。文件名和业务背景在对应记录中 |
| `actor`、`membership`、`audit` | 本机构员工和客户访问账号的编号及用户名、岗位、可追溯的业务动作 |
| `cargoedition`、`certificateversion_catalogues` | 授权资料的导入文本及摘要、核对底稿和资料版本的多对多关系。资料含许可内容，交还前需核实使用及移交范围 |
| `officelink`、`officetransfer` | 保留本机构视角的连接和交接版本。收方只获得已发布版本及其本地记录，未接收原件、对方私有依据和连接邀请码不交还 |

包含本机构已关闭经营扩展的历史业务。不导出其他机构的原始表、口令散列、会话、成员邀请、门户邀请、登录计数或请求重放缓存。数据库访问权限、模型密钥和外部账号由部署方另行处置。交还包供独立读取及受控迁移，不提供自动重建登录身份、覆盖现有数据库或清空源库的能力。

### 从签收原件复查更正

在已验证的交还包中，从 `proofposting` 的 `notice_id` 找到 `carriernotice`。后者的 `data.path` 指向原件。若有 `reading_id`，按它找到 `proofreading` 的模型名称、字段依据和读取人员。用 `decision` 查看原取值、改动和理由。再沿 `event_id` 找到 `carrierevent` 中的实际签收人、件数、时间和凭单号。该事件的 `order_id` 对应 `carrierorder`，通过 `shipment_id` 可复核单票状态。任一笔签收都可以在不调用模型的情况下核对。

## 实例暂停、封存与恢复

以下操作影响整个部署及其全部机构。单家机构日常取数只使用上面的 `handback`。**暂停会使现有会话、未使用的成员和门户邀请以及待领取的机构连接邀请失效。** 恢复服务后需重新登录，必要时重新发出邀请。不要在营业中试运行这些变更命令。

### 先复核范围

在部署主机使用同一版本及目标数据库配置。先停止上游系统向旧实例投递，停止定时导入和同步，等待工作进程完成，核实外部提交结果，取得停服授权。记录未办结的单票、未结清的应收和应付、预估费用及其交接人。数量按单票和费用行列出，不能当成总金额或欠款证明。需另查原币账及付款流水。查看命令不写入业务。

```sh
.venv/bin/python manage.py departure status
.venv/bin/python manage.py departure history
```

确认输出中的机构、培训标志、状态、在办数量、外部交换及临时访问数量。从本次结果取 `confirm` 作为下面的 `CONFIRM`，不要自动串接查询和确认。已有业务提交、范围变化或摘要过期时，重新核对后再决定。停用前已进入的业务写入会先完成。新登录、员工和门户业务会被阻止，HTTP 健康检查返回 503。部署层的连接排空、停掉队列及其他直连数据库写入仍由运维人员负责。

```sh
.venv/bin/python manage.py departure pause --confirm "$CONFIRM" --evidence "批准停服 CHG-601"
.venv/bin/python manage.py departure status
```

### 再核对签收及备份

1. 在本轮暂停后为每家正式机构分别执行交还、独立读取和对账。留存约定渠道的签收证明。培训机构不需要签收。用最新的交还包及其摘要填写受控目录中的 `receipts.json`。示例的摘要占位符需要替换成真实的 64 位十六进制校验和，`file` 相对于签收清单所在目录。不要把一个机构的清单或签收材料发给另一个机构。
2. 在[已配置的备份计划](recovery.md#计划演练与保留)中运行 `run --force` 新建最终实例快照。对这一份快照执行 `exercise --name "$ARCHIVE" --to "$UNUSED_TARGET"`，目标必须是新的独立数据库或文件。核对结果并用 `hold --name "$ARCHIVE" --reason "退出留存"` 保护同一份快照。另行测试在独立环境复原。保留受保护的异地副本并按部署方规则复查。
3. 重新执行 `departure status`，核对各机构的交还编号和摘要，使用这次的确认值。以下 `ARCHIVE` 是计划内文件名，`SNAPSHOT_SHA` 是整库快照摘要，各机构的摘要独立记录。

```json
[
  {
    "workspace": 18,
    "file": "agency-18.zip",
    "sha256": "替换为该机构交还包摘要",
    "receipt": "签收单 ACK-0061"
  }
]
```

```sh
.venv/bin/python manage.py departure seal --confirm "$CONFIRM" \
  --repository "$BACKUPS" --archive "$ARCHIVE" --sha256 "$SNAPSHOT_SHA" \
  --receipts "$DELIVERY/receipts.json" --evidence "批准封存 CHG-601"
.venv/bin/python manage.py departure history --event "$EVENT_ID"
```

封存核对实际文件、收件机构、当前交还版本、签收依据、备份计划、演练记录和现库内容。缺项、重复、字节不符、归档后数据变化、取消保护或未完成演练都会阻止封存。系统无法代替运维人员核实签字或外部签收的真实性。命令返回的事件编号可用于复核。事件与签收依据只供部署方保管，单家交还包不包含实例历史。

封存会让实例保持离线，保留数据库、原件及事件历史。最终快照形成于本次封存决定之前，恢复该快照后仍处于暂停状态。将封存决定与备份计划记录另外留存。云资源、域名、密钥、快照保留期、第三方订阅、旧主机退役及到期销毁须单独处理。工具不删除业务库或关闭基础设施。

### 经批准恢复

复核当前数据库、运行版本及恢复依据。确保旧实例不会并行受理相同业务。若已封存或使用恢复副本，先确认目标环境与外部服务的切换顺序。重新执行 `departure status` 后使用对应实例的最新确认值。

```sh
.venv/bin/python manage.py departure resume --confirm "$CONFIRM" --evidence "批准切换 CHG-602"
.venv/bin/python manage.py departure ready
```

`ready` 在服务仍暂停或封存时返回非零状态。恢复后先复查账号授权、公司和培训标志、单票与原件、最近应收应付和账龄、AI 方案与复盘，在受控条件下验证新业务，再开放入口。重新启用不会恢复旧会话或旧邀请。
