<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 业务与 AI 如何共同工作

[架构决策](../specs/decisions/003-native-work.md)规定可依赖方向。
程序保持一个部署、一个事务数据库和 Django 迁移图。
旧的 `ops.models` 导入名仍然可用，租户、成员、通用版本记录、审计和回执的定义已移至 `ops.foundation`，没有搬迁表或改写数据。

| 位置 | 维护责任 |
| --- | --- |
| Web、路由和 `ops.interfaces` | 页面、输入与输出，装配助手和应用服务 |
| `ops.intelligence`、`assistant`、`questions`、`decisions`、`reading`、`intents` | 解释、提取、比较与建议 |
| `ops.actions`、`interaction`、`dialogue`、`explore` 及各业务应用服务 | 组织查询、草稿、预演、实办和移交，保留机构和岗位约束 |
| `ops.semantics` 与 `policies` | 字段、关系、指标、授权口径与规则 |
| `ops.kernel`、货代领域模型、金额及费率 | 货代业务约束与复算 |
| `ops.foundation`、`facts`、区域和本地化基础 | 身份、版本、机构和依据 |
| `ops.adapters` | 存储及外部服务的具体驱动 |

## 从意图到业务事实

[业务视图目录](view-directory.md)按机构、岗位和启用的模块生成入口。模型用原文段号和授权标识提出导航，业务应用核对原文、选择和范围后生成视图。客户端复用同一目录登记路由、菜单和搜索。工作区标识、分析对象、办理操作分别建模。

一次[查询](explore.md)先经当前机构的对象目录核对全部条件，再由应用服务返回样本范围、单位和来源。侧栏或卡片保留一份[工作记录](companion.md)，重新打开时对比原依据与实时业务。用户可以继续修改视图、草稿和步骤。

需要改变业务时，助手和常规入口共用[业务规则](business-actions.md)。预览在可回滚的事务中测算，记录被引用的事实及影响，显式确认时复核。正式办理同时保存结果、[变更和留存依据](evidence.md)。已入账的款项若需更正，通过后续冲销保留原交易。对话、业务版本与[模型运行记录](quality.md)分别按各自的用途和权限读取。

## 维护规则

- 新增工作页时核对[接入要求](view-directory.md#接入新业务)。`scripts/check_destinations.py` 比对 React 注册、服务端授权、模型目录和实际路由匹配。
- 由 `ops/<模块>/models.py` 声明本模块的结构。基础货代模型沿用 `ops/models.py`，迁移归属为 `freight`。
- 基线迁移 0193 后的结构变更按 `编号_模块名_用途` 分步迁移。跨模块关系由声明关系的一方负责。数据迁移内容另行评审。
- `.venv/bin/python scripts/check_boundaries.py` 解析静态导入和直接使用常量的动态导入，核对依赖方向及结构归属。检查覆盖函数内部导入、按已知包名和 `__package__` 解析的相对导入。逆向引用会失败，没有历史豁免。
- `ops.parsing` 负责本地原文和表格取值，`ops.application` 保存申请、版本、授权和运行计量。收件、签收和供应商账单的可选模型提取由交互层接入。独立进程验证未加载任何 AI 或交互模块时仍能核对原文、换算重量、加载单证、签收、应付和盈利核算。
- 仅依赖 Python 标准库的计费内核用无第三方模块的进程独立复算。传入的计费方式、合同除数、进位、精度和档位由原有运价逻辑校验。实际报价与导入预览使用同一计算。
- 本地运行 `.venv/bin/python manage.py test ops.tests.test_layers ops.tests.test_ratefiles --product base` 复验分层及空运计价。结构检查进入持续集成，另由 Django 检测未生成的迁移。
