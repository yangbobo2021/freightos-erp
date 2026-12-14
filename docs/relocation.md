<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 将本机版迁入 PostgreSQL

`relocate` 供部署人员一次性迁入**已暂停的整个本机实例**。正式机构和培训空间按原标志保留，共用的账号、客户门户授权、历史停用扩展记录一起转移。若只交还一家公司的材料，见[按机构交还资料](handback.md)。同种引擎内的恢复见[快照与演练](recovery.md)。

## 约定停写窗口

1. 先以合成数据执行下方演练。在目标基础设施上核实权限、磁盘容量、预估耗时、网络隔离和恢复方案。整个窗口只准一个实例对外写入。连同有待处理的邮件、交接和外部接口一起安排停写与补录。
2. 使用相同发布版本，先在本机实例完成升级并做可恢复的独立备份。记录业务截止时点、机构、岗位、单票数、账单原币金额、欠款和待跟进事项。确认不在隔离试用实例中。只有受信任的来源可用于切换。
3. 在本机部署目录执行以下命令。先读 `status`，核实范围，取得本次 `confirm` 后才继续。将 `PAUSE_ID` 和 `CHANGE` 分别设置为该值和内部批准编号，`SNAP` 指向专用加密存储中的新文件。不要在变量中写入口令或个人资料。

```sh
set -eu
umask 077
PY=.venv/bin/python
"$PY" manage.py migrate --check
"$PY" manage.py departure status
"$PY" manage.py departure pause --confirm "$PAUSE_ID" --evidence "$CHANGE"
"$PY" manage.py snapshot backup --output "$SNAP"
"$PY" manage.py snapshot verify "$SNAP"
```

暂停会使原登录和临时邀请失效。将快照和同名 `.json` 清单一起通过受控渠道送到目的主机，另行传递 `Verified sqlite3 archive` 行末的整个文件 SHA-256。保持原实例暂停，停掉源端后台任务。只读快照无法得知源端是否又被人为启用。

## 在目标主机预检

设置服务器环境。维护进程的 `PORTFOLD_DATABASE_URL` 指向目的集群中已有的维护库，账号须有新建数据库、建表、修改新库名称及清理自建临时库的权限。使用直连、默认 `public` 架构和 UTF-8。给临时目录留足一份源快照的空间。切换期间排除其他管理操作。

```sh
set -eu
umask 077
PY=.venv/bin/python
NEW=portfold_live_01
"$PY" manage.py relocate "$SNAP" --sha256 "$DIGEST" --to "$NEW"
```

- `DIGEST` 来自独立渠道。预检只读源文件，使用私有临时副本检查完整性、外键、迁移版本、字段和最近的暂停事件。预检不建目标库。近期在隔离模式暂停的快照会被拒绝，历史归档可能没有隔离标识，仍须独立核实来源。
- 逐个核对 `workspaces` 的名称、培训标志、机构时区、编号计数、单票、岗位、原件和 AI 方案数量。`charge_lines` 是按方向、币种、费用状态分别汇总的费用行面额，包含有对应状态的历史行。部分收付后的余额应另查[业务账](journal.md)。
- `source` 是原快照清单的业务摘要。`content_sha256` 按统一字段类型和顺序重新计算，覆盖所有持久业务模型、内置帐号及权限。新库自行安装迁移历史。排除旧会话和临时人员、门户邀请。各类摘要的核对范围不同。只在受控位置保存输出。
- [SQLite 的数值存储](https://www.sqlite.org/floatingpoint.html)和 [Django 的小数转换](https://docs.djangoproject.com/en/5.2/ref/databases/#decimal-handling)有限制。迁入前校验保存值、应用读取值和目标字段精度。不可靠时报告表、主键及列名。回原环境核对单据和业务值，经授权纠正，再重新暂停和备份。不能靠迁移恢复已经丢失的小数。

## 执行与复核

在**同一维护环境**设置 `PREVIEW_ID` 为已审阅的预检 `confirm`，再次核对目标库名与变更编号。

```sh
"$PY" manage.py relocate "$SNAP" --sha256 "$DIGEST" --to "$NEW" \
  --confirm "$PREVIEW_ID" --evidence "$CHANGE"
```

工具在新临时库安装结构，用[逐行 COPY](https://www.psycopg.org/psycopg3/docs/basic/copy.html)迁入，核对[数据库约束](https://www.postgresql.org/docs/current/sql-set-constraints.html)、原件、每表行数与内容摘要，按已用历史编号推进[序列](https://www.postgresql.org/docs/current/functions-sequence.html)。核对成功后额外写入暂停记录，再将临时库[更名](https://www.postgresql.org/docs/current/sql-alterdatabase.html)为指定目标。已有库不会被替换。失败时保持停写，排查原因。异常断电后可能留有独立的 `portfold_stage_*` 临时库，需核对身份和记录，避免误用，切勿批量清库。

1. 核实返回状态 `paused` 和内容摘要，将维护命令的连接切换到**新库**，检查应用账号的授权。不要在迁入库执行初次开通。服务仍保持外部隔离。
2. 在新库运行 `manage.py migrate --check`、`manage.py departure status` 和 `manage.py departure history --event "$EVENT"`，查看本次事件和账款范围。保留迁入后独立快照并设置新备份计划。
3. 由授权人员确认可以启用，使用新库状态的最新确认值执行 `manage.py departure resume --confirm "$RESUME_ID" --evidence "$RELEASE"`。重新登录，按岗位抽核原始来件、提单、海空费用、账龄、核销、分析下钻和 AI 复盘。再切换业务入口并核对第一笔新单编号。
4. 启用前若需撤回，隔离目标后可经批准恢复原实例。新库已经产生新记录时，停止写入并保护双方快照，逐笔对账处理差异。此命令没有双向同步或自动回切能力。

## 用合成资料演练

已安装锁定依赖和 PostgreSQL 服务端工具的开发机上运行 `.venv/bin/python scripts/relocation_check.py`。演练自建文件和只用本地套接字的临时集群，核对暂停与拒绝覆盖、模拟中断、历史编号、三位小数、日期、用户授权、原件、空海运复盘、恢复接单和错误快照。不会使用现有实例连接。
