<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 实例备份与恢复

维护者在部署主机使用当前版本的 `manage.py`，环境和数据库连接与该实例一致。每次确认目标的归属、磁盘空间、维护时段与权限。先选定受控目录，示例假定 `BACKUPS` 已设置为该目录的绝对路径。把路径换成每次新建的名称。生产数据和真实备份不能放入公开仓库、构建日志或普通试用环境。

## 备份一份实例

```sh
set -eu
umask 077
test -n "${BACKUPS:?}"
PY=.venv/bin/python
ARCHIVE="$BACKUPS/portfold-$(date -u +%Y%m%dT%H%M%SZ)"
"$PY" manage.py snapshot backup --output "$ARCHIVE"
"$PY" manage.py snapshot verify "$ARCHIVE"
```

快照包含整库所有公司和账号，也包含原来已关闭的经营扩展记录。未指定输出时写入部署目录下 `.local/backups`，文件与同名的 `.json` 清单必须成对保留。文件权限为仅维护账号读写。工具不加密内容。将其保存在受限的加密存储中，按机构制度另存独立副本。另行保存受控的部署版本、运行配置、访问授权和密钥恢复流程。清单中没有可用于重建运行环境的凭据。

清单保存创建时间、归档大小及 SHA-256。第二版另外记录有序业务内容摘要和表级行数，范围包括 `ops_` 持久表、用户主表和迁移记录。临时登录会话、人员邀请和客户邀请会在新目标清除，三张表不参与比对。所有二进制值均计入内容摘要。有独立校验值的单证、附件、原始邮件、供应商来件、门户补件、回款通知、海空预报会额外核对文件。清单及归档的摘要能发现不一致，不能证明来源可信。

- SQLite 使用 [在线备份接口](https://www.sqlite.org/backup.html) 制作副本，在该副本上检查数据库完整性、外键与业务内容。仅支持文件型实例。
- PostgreSQL 使用 [导出的事务快照](https://www.postgresql.org/docs/current/functions-admin.html#FUNCTIONS-SNAPSHOT-SYNCHRONIZATION) 和 [pg_dump 的快照参数](https://www.postgresql.org/docs/current/app-pgdump.html) 让归档与内容核对读取同一时点的数据。在默认 `public` 架构上运行，维护账号需要读表和导出权限。执行期间不应变更架构。账单等业务可继续办理，快照时点以后的新记录需要后续备份或其他恢复措施。
- 命令失败时不能把该次文件当作有效副本。应保留上一份验证过的副本，排查存储、数据库连接和原件摘要。原件摘要不一致时先保护现存数据库和凭据，交由负责团队核对，不自动修改原件。

## 恢复至独立目标

只恢复从受信任渠道获得的归档。先在隔离环境核对部署版本和数据库类型。参阅 [pg_restore 文档](https://www.postgresql.org/docs/current/app-pgrestore.html)，恢复 PostgreSQL 自定义格式归档可能执行源数据库中的指令。禁止将不明来源的文件交给此工具。

```sh
"$PY" manage.py snapshot verify "$ARCHIVE"
# SQLite 目标是不存在的新文件
"$PY" manage.py snapshot restore "$ARCHIVE" --to "$BACKUPS/drill.sqlite3"
# PostgreSQL 目标是当前受控集群中尚未建立的数据库
"$PY" manage.py snapshot restore "$ARCHIVE" --to portfold_isolated_drill
```

两条恢复命令按实例类型选一条。PostgreSQL 维护连接必须指向可连接的现有数据库，账号须有单独建库权限。恢复端不会主动切换服务，不覆盖任何已有数据库或文件。若新 PostgreSQL 库恢复失败，保留现场并明确隔离，不要让应用连接该库。命令不迁移数据库类型，不负责 PostgreSQL 集群级角色、权限和其他基础设施。

| 输出 | 可以确认的范围 |
| --- | --- |
| Verified | 归档字节和清单一致。PostgreSQL 还检查归档目录，未逐表恢复 |
| Content matched | 第二版业务内容一致。SQLite 验证副本时和两种新目标恢复后都检查 |
| Legacy backup | 第一版仍可恢复，原清单没有业务内容摘要，需另行对照来源 |
| Restored | 已创建新目标并清除登录会话与邀请，原业务连接未改变 |

为隔离演练单独配置账号、网络、部署密钥与数据库。保持对外服务关闭。核对业务时点、已迁移版本、收件原文、分单、应收应付、核销、主管结论和审计。对照客户、代理和外部往来记录，核实快照时点后的变化。由获授权人员决定是否切换。对演练副本和归档按批准的制度管理。此工具不提供异地复制、连续日志重放或故障自动切换。

## 验证用例

[运行复核](verification.md)在隔离库通过应用办理两票空运和一票海运，资料均为构造。空运的一笔客户汇款在核销后被退回，海运有客户交期延误和额外采购成本。恢复后从审计岗位重新取得成效、毛利和结算状态，再由原机构各接收一份新委托。原始实例不应增加委托。另行模拟备份期间收到更正、原件校验不符、已占用目标、旧版快照和归档内容与清单时间不一致。此演练不会访问真实业务库，不能替代在目标基础设施上的正式演练。
