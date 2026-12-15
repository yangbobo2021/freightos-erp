<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 在独立服务器运行港序

供部署负责人使用。以下命令在仓库根目录执行，适用于一台受控 Linux 主机、一套服务、一个 PostgreSQL 17 集群。团队可以在同一个业务库中建立多家公司和分支。单机方案计划内升级会中断服务，未包含异地高可用、持续日志归档、域名、机房或第三方服务账号。

## 上线前

- 准备 Linux、Git、Python 3.12、Docker Engine 和支持 [Compose 等待服务就绪](https://docs.docker.com/reference/cli/docker/compose/up/)的 Docker Compose V2。先在独立主机用合成资料完成演练。部署操作员需有管理本机容器的权限。
- 指定唯一的受控部署目录。示例采用 `/srv/portfold/live`，父目录由运营方准备。配置、密钥、版本清单与备份目录保存在这里。业务数据库和证书另存于该实例的 Docker 命名卷。**只保存配置目录无法恢复业务记录。**
- 对公网服务准备独立 DNS 名、主机防火墙、受控网络和证书续期条件。确认客户资料与业务服务器放置地点，约定数据恢复目标与停机窗口。正式使用前复核 [Django 部署清单](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)。公开端口仅由代理监听，应用和数据库不直接发布端口。
- 由负责人选定通过核验的提交，核实操作者、代码来源及计划。工具用 Git 中的内容构建，不会取未提交的工作副本。保留旧镜像、正式配置与备份，记录 `git rev-parse HEAD` 的完整提交号。

## 首次开通

```sh
set -eu
umask 077
PF=/srv/portfold/live
python3 deployment/host.py "$PF" init --host erp.example.com
python3 deployment/host.py "$PF" validate
python3 deployment/host.py "$PF" build
python3 deployment/host.py "$PF" db
python3 deployment/host.py "$PF" migrate
python3 deployment/host.py "$PF" manage bootstrap
python3 deployment/host.py "$PF" start
python3 deployment/host.py "$PF" status
```

将示例域名替换为获授权的实际域名。上述步骤中只有 `start` 会启动对外入口。首次使用时在终端输入正式机构名、管理员账号、显示名称和独立口令。命令不会预置管理员，也不会发送邀请。想同时建立有虚构业务的独立培训空间，可在开通时明确使用 `manage bootstrap --training`。正式机构仍为空白。迁入已有业务时跳过 `bootstrap`，见下方迁入说明。

- 需要在受控主机本地试装时，新建另一份目录并使用 `init --host localhost`。入口只绑定回环地址，默认 `https://localhost:18443`，HTTP 端口 18080。可用 `--http` 和 `--https` 改成本机空闲的不同高端口。此模式使用 [Caddy 内部证书](https://caddyserver.com/docs/automatic-https)。在隔离的演练客户端单独信任本次公有根证书，无需更改系统级信任。不要拷贝证书私钥。
- 正式域名模式监听 80 和 443，由 [Caddy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) 处理 HTTPS 和转发。部署假设该代理直接面向客户端。需要额外负载均衡器时，应重新核对 TLS、请求头、超时和来源配置。启动成功只表示容器完成检查。仍须从真实客户端验证 DNS、证书、重定向和业务路径。
- `status` 显示项目号、提交、数据库和容器状态。检查 `https://实际域名/api/health/` 返回 `{"ok":true}`，页面可以加载脚本与样式，登录后只看到授权机构。在「空间设置」确认时区、本位币、语种与岗位。先在培训空间演练委托、单证、账单、复核和分析。正式单据必须来自实际业务。

默认对服务域名启用一年 HSTS，不自动扩展到其所有子域，也不自动声明预加载。部署检查会报告 `security.W005` 和 `security.W021`。域名负责人应核实所有受影响站点是否能够长期提供 HTTPS，并按实际策略决定是否调整。参见 [Django 的 HSTS 部署说明](https://docs.djangoproject.com/en/5.2/ref/middleware/#http-strict-transport-security)和 [MDN 对子域与预加载的解释](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Strict-Transport-Security)。预加载标志本身不会提交域名。

## 数据与运维权限

| 对象 | 范围 |
| --- | --- |
| 网关 | 只转发到应用，持有服务证书，不能直接访问存储网络 |
| 日常应用 | 以非特权用户运行，使用 `portfold_app`，持有日常业务表的读写权限，不能新建数据库、在默认架构建表或更改迁移历史 |
| 维护容器 | 仅按需运行，以 `portfold_owner` 执行迁移、业务授权和独立恢复。主机的 `archives` 挂载为 `/archives` |
| 数据库 | 首次初始化时创建两个角色，维护和应用密码分别保管。架构部署后按[表和序列分别授权](https://www.postgresql.org/docs/17/sql-grant.html) |
| 数据保留 | `stop` 停网关和应用，`shutdown` 同时停止数据库。两者保留数据卷。重启先 `db` 再 `start` |

主机目录及 `keys` 仅部署账号可进入。各子文件以只读方式单独挂载给需要的容器，详见 [Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets/)。复制、恢复和轮换时保留目录限制。密钥与备份均需放在受控加密存储，另外保存独立加密副本。不要打印、提交或发送实例目录。数据库初始化后只替换密码文件不会改变数据库角色口令，轮换时需同步更新角色与文件，再在维护窗口重启验证。

### 可选外部模型

默认可以在本地办理。需要外部服务时，先确认机构许可、数据范围和费用。部署人员通过主机密钥管理流程准备单独的文件，在私有的 `instance.json` 中选择服务商与型号。

| 服务商 | `ai_provider` | `model` | 主机凭据 |
| --- | --- | --- | --- |
| OpenAI | `openai` 或省略 | 获授权的型号 | `keys/optional_model`，初始为空 |
| 智谱标准 API | `bigmodel` | `glm-5.3-flash` | 另建 `keys/glm_standard`，使用标准 API Key |

保留实例和 `keys` 目录的 0700 权限。参照安装时生成的文件，按容器身份设置独立挂载文件的只读权限（默认 0444），不要使用软链接、硬链接或复用另一服务商的文件。只有日常应用挂载所选模型凭据。登录口令、数据库密码和模型密钥均不得出现在命令行参数、配置清单或公开演练中。

智谱默认仅供培训空间使用。只有正式资料获准提供给该服务商时才可将 `glm_training_only` 显式设为 JSON 布尔值 `false`。本机[助手测试配置](assistant.md)与部署主机相互独立。

执行 `validate` 后，在维护窗口执行 `start` 重建挂载。更换服务商后，管理员须在对应机构重新启用，经办人仍需[主动调用](intelligence.md)。回退至未支持智谱的版本之前，先关闭机构的外部模型并恢复原模型配置。需要撤销凭据时，在服务商处撤销，停用机构授权并重新创建应用容器。仅移除主机文件无法让已启动的进程忘记配置。

## 本地识别

应用镜像自带英语与简体中文[扫描识别](intake.md#扫描件与多页核对)。每个应用进程同一时间只处理一份，超时或繁忙时由经办人重试。部署演练要求在 HTTPS 上实际上传委托和供应商扫描件，复核来源与页码，并在重开记录后核对证据。

## 从本机迁入

先按[本机迁入服务器](relocation.md)完成停写、备份和独立核实。运行 `init`、`build` 和 `db` 后，保留新建的空库作为维护连接。将可信快照及清单放到私有的 `$PF/archives`，按挂载的维护账号安排读权限。重复预检、核对目标和摘要、再执行，示例新库名为 `portfold_cutover`。

```sh
python3 deployment/host.py "$PF" manage relocate /archives/local.snapshot \
  --sha256 "$DIGEST" --to portfold_cutover
python3 deployment/host.py "$PF" manage relocate /archives/local.snapshot \
  --sha256 "$DIGEST" --to portfold_cutover --confirm "$PREVIEW_ID" --evidence "$CHANGE"
python3 deployment/host.py "$PF" migrate --database portfold_cutover
python3 deployment/host.py "$PF" manage --database portfold_cutover departure status
```

暂停状态不允许启动。复核全部机构和交接记录后，再按下方启用步骤用新库名和本次核对值恢复。保留原实例停写，另建备份计划。

## 备份、升级与返回原版本

以下是一条保留原库的切换路径。示例假定当前镜像及绑定配置未被覆盖，`PF` 为同一目录，主机上有足够空间同时保留旧库、归档和新库。先在目标环境验证恢复耗时和业务口径。变更代号请使用机构内部实际批准记录。需要持续运行的计划与保留策略见[恢复指南](recovery.md)。

1. 从现有 `status` 和 `instance.json` 记录完整旧版提交和原数据库名。准备好目标提交并核对来源。执行 `build --revision "$NEXT"` 预先构建新镜像，不切换现有服务。保持数据库大版本不变。数据库主版本变更需遵循 [PostgreSQL 版本升级说明](https://www.postgresql.org/support/versioning/)另行演练。
2. 暂停外部提交和异步任务，核实各机构范围和在途交换。取得 `status` 返回的最新确认值 `PAUSE_ID` 后暂停，在旧版本下留存全库快照、清单和异地副本。示例文件和目标库名每次改用新名称。

```sh
python3 deployment/host.py "$PF" manage departure status
python3 deployment/host.py "$PF" manage departure pause --confirm "$PAUSE_ID" --evidence "$CHANGE"
python3 deployment/host.py "$PF" stop
python3 deployment/host.py "$PF" manage snapshot backup --output /archives/release-01.dump
python3 deployment/host.py "$PF" manage snapshot verify /archives/release-01.dump
python3 deployment/host.py "$PF" manage snapshot restore /archives/release-01.dump --to portfold_next_01
```

3. 确认恢复返回 `Content matched`。新库运行目标版本的 `migrate`，完成结构升级和应用授权。核对部署检查与暂停记录、迁移状态、单票、原件和财务抽查结果。

```sh
NEW=portfold_next_01
python3 deployment/host.py "$PF" migrate --revision "$NEXT" --database "$NEW"
python3 deployment/host.py "$PF" manage --revision "$NEXT" --database "$NEW" migrate --check
python3 deployment/host.py "$PF" manage --revision "$NEXT" --database "$NEW" departure status
```

4. 根据目标库最新暂停状态和授权决定是否恢复。在客户端网络隔离下启用新库，检查登录、访问控制、账龄、交接和第一笔业务，再正式放行。以下 `RESUME_ID` 来自目标库单独的当前状态，不能复用原库值。仅同版本迁入时将 `NEXT` 设为当前提交号。

```sh
python3 deployment/host.py "$PF" manage --revision "$NEXT" --database "$NEW" \
  departure resume --confirm "$RESUME_ID" --evidence "$RELEASE"
python3 deployment/host.py "$PF" start --revision "$NEXT" --database "$NEW"
python3 deployment/host.py "$PF" status
```

`start` 先检查结构、应用账号和运行状态，服务容器启动后才保存新选择。失败时先查 `status` 和实际容器，保持入口关闭。若未接收新数据，可停止新入口、确认新库暂停后，使用保存的旧提交和原库名逐步核对、恢复并启动原版本。若新库已有新增或变更，先停写并分别保存两侧副本，按业务编号、回执、单证、收付款和审计记录处理差异，经授权确认后再选择唯一写入点。不能把旧版程序直接指向升级过的数据库。

## 可重复演练

[部署检查](../.github/workflows/deployment.yml)在隔离 Linux 运行器按提交构建镜像，创建合成公司、独立培训空间和临时浏览器证书环境。检查真实 HTTPS 办单、中英文扫描识别、空运进口跨币种制单、重启、恢复到新库、禁用旧会话及恢复后的新单。证书只加入运行器内[单独的 Chromium 用户目录](https://chromium.googlesource.com/chromium/src/+/HEAD/docs/linux/cert_management.md)。配置只用于演练，不能提供对特定客户基础设施、真实网关证书、数据量和灾备目标的验收结论。
