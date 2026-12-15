<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 业务与 AI 如何共同工作

[架构决策](../specs/decisions/003-native-work.md)规定可依赖方向。
程序保持一个部署、一个事务数据库和 Django 迁移图。
旧的 `ops.models` 导入名仍然可用，租户、成员、通用版本记录、审计和回执的定义已移至 `ops.foundation`，没有搬迁表或改写数据。

| 位置 | 维护责任 |
| --- | --- |
| Web、路由和 `ops.interfaces` | 页面、输入与输出，装配助手和应用服务 |
| `ops.assistant`、`questions`、`decisions`、`reading`、`intents` | 解释、提取、比较与建议 |
| 各业务应用服务 | 执行已有流程，保留机构和岗位约束 |
| `ops.semantics` 与 `policies` | 字段、关系、指标、授权口径与规则 |
| `ops.kernel`、货代领域模型、金额及费率 | 货代业务约束与复算 |
| `ops.foundation`、`facts`、区域和本地化基础 | 身份、版本、机构和依据 |
| `ops.adapters` | 存储及外部服务的具体驱动 |

## 维护规则

- 由 `ops/<模块>/models.py` 声明本模块的结构。基础货代模型沿用 `ops/models.py`，迁移归属为 `freight`。
- 基线迁移 0193 后的结构变更按 `编号_模块名_用途` 分步迁移。跨模块关系由声明关系的一方负责。数据迁移内容另行评审。
- `.venv/bin/python scripts/check_boundaries.py` 解析静态导入和直接使用常量的动态导入，核对依赖方向及结构归属。现有应用层中 36 条向智能层的历史耦合在工具内逐对列明。移除时必须同步删去旧例外，新增逆向引用会失败。
- 仅依赖 Python 标准库的计费内核用无第三方模块的进程独立复算。传入的计费方式、合同除数、进位、精度和档位由原有运价逻辑校验。实际报价与导入预览使用同一计算。
- 本地运行 `.venv/bin/python manage.py test ops.tests.test_layers ops.tests.test_ratefiles --product base` 复验分层及空运计价。结构检查进入持续集成，另由 Django 检测未生成的迁移。
