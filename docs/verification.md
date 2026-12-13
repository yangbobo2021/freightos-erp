<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 运行复核

在已经安装锁定依赖的检出目录执行。首次完整检查需要 PostgreSQL 客户端、服务端命令和 Playwright Chromium。示例使用本机 Chrome，可去掉环境变量使用 Playwright 安装的浏览器。

```sh
PORTFOLD_BROWSER=chrome ./scripts/verify.sh --postgres base
```

- 完整流程从迁移在新库建表。文件型 SQLite 和单独的 PostgreSQL 集群都会运行事务并发、业务场景、备份恢复。流程会检查生产设置和静态资源，用一个独立目录测试启停、端口占用和首次初始化。最后在临时库中运行浏览器场景，结束后移除临时库。
- 第二个参数选择验收范围。`base` 只运行货代核心及通用运行检查，`operator` 单独复查经营扩展，`all` 运行两组。省略时沿用全量。没有参数时检查本地 SQLite、启动器与浏览器。CI 将 `--sqlite-only`、`--postgres-only` 和 `--browser-only` 与两套产品配置交叉运行，独立记录结果。行业扩展用到的外部文件只在扩展任务下载。
- PostgreSQL 检查自行建立仅监听本地套接字的临时集群。恢复演练比较所有持久化业务表，清单覆盖空表。另行核验原文件校验和、持久化流水、会话和邀请失效、损坏文件拒绝和不覆盖现有库。演练成功仅说明测试环境可恢复，运营环境仍需对实际备份进行隔离恢复演练和保留期管理。
- 浏览器首个文件 `00-export.spec.ts` 在干净实例验证初始账户、培训组织和空白业务。其余测试可单独运行，会在独立的浏览器测试实例中创建所需数据。

## 核查两套场景

- `.venv/bin/python scripts/check_suites.py` 使用 Django 和 Playwright 的实际发现结果，确认两种配置没有重复和遗漏。核对[基本目标](capabilities.md)引用的每个测试是否存在。新增核心目标如果只有扩展场景会报错。完全没有测试的目标会单列，增加 `--complete` 要求这些目标也有引用。发现测试不代表测试已通过或独立验收完成。
- 后台日常检查在 `manage.py test` 后加 `--product base` 或 `--product operator`。业务测试基类按 `extensions` 分组。其他专用场景在测试类或方法上用 `@tag("operator")` 明确标注。浏览器检查以 `web/operator-suites.json` 列出需启用扩展的测试文件。
- 默认的浏览器验收机构和 `--product base` 的后端环境不允许通过机构保存操作开通或保留经营扩展。涉及开通、停用和旧数据处理的检查在扩展组中单独执行。生产实例仍按[授权范围](scope.md)管理。

## 日常开发

只为快速验证当前模型和页面，可以在测试环境直接按模型建表。先构建前端，随后运行相关业务包。以下命令不检查数据库迁移和恢复，发布时必须运行上面的完整流程。

```sh
PORTFOLD_ENV=test PORTFOLD_DATABASE_URL=sqlite:///:memory: PORTFOLD_TEST_DISK=1 PORTFOLD_OPENAI_API_KEY='' .venv/bin/python manage.py test --settings=portfold.test_settings ops.tests.test_hubs ops.tests.test_sharing
npm --prefix web run build
PORTFOLD_BROWSER_QUICK=1 PORTFOLD_BROWSER=chrome npm --prefix web run e2e -- tests/hubs.spec.ts
```

业务覆盖和外部对接证据见[对标方法](benchmark.md)与[核查清单](capabilities.md)。
## 从受理到学习的交叉核验

`ops.tests.test_decision_cycle` 在没有经营扩展的机构中，通过业务接口办理两份合成空运出口委托。六个岗位分别完成定价、审批、操作、收付、独立账单复核和审计核对。每份委托有独立报价、成交记录、运输单据和签收节点。测试把两票应收和两票应付各合并为一张账单，核对结清后两笔建议的履约证据，再模拟银行退回并由主管整笔冲回。旧评价保留。新的复盘不再支持原定价偏好，依赖旧依据的第三个待确认方案应停止执行。

该用例使用本地引擎和测试库，不连接银行、承运人或模型服务。浏览器中的分岗操作、报价、运输计划、账单及问答见 `web/tests/{referrals,impact,results,learning,billplans,questions}.spec.ts`。
