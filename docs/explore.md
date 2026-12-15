<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 跨对象查询与计量

业务视图、助手和导出共用 `POST /api/explore/`，名称来自 `GET /api/semantics/?reports=1` 的当前授权目录。查看客户、委托、报价、单票、集运、空运及海运订舱、货物、货柜、运输段、单证、费用、账单、收付款、核销和任务时，先在当前机构核准对象、字段和关联，再分批读取。返回的 `fields` 同时说明单位、来源及时间口径。任务沿用产品开关。与经营报表共用开单日、运输里程碑、实际开账、税额调整和汇率实现。

## 从业务目标到核对

在助手中输入「今年中国出口美国、DDP、毛利率低于 5%、目的港费用超过原预估 20% 的空运业务」。本地解释器接受完整的中英文条件，无法解释的附加限定会阻止本次操作。毛利采用可比的单票原币，跨币种时需有权选择已复核的汇率表、估值日和目标币。结果会带回版本、业务依据、汇总和可继续操作的视图。允许直接提交等价的数据结构。

```json
{
  "view": {
    "kind": "shipments",
    "filters": {"mode":"air","direction":"export","from_country":"CN","to_country":"US","incoterm":"DDP"},
    "columns": ["number","customer.name","opened_on","margin_pct","actual_profit","destination_estimate","destination_cost","destination_overrun_pct"],
    "group": ["destination"],
    "sort": ["-destination_overrun_pct"],
    "definition": {
      "where": {"all":[
        {"field":"opened_on","op":"this_year"},
        {"field":"stage","op":"ne","value":"cancelled"},
        {"field":"margin_pct","op":"lt","value":"5"},
        {"field":"destination_overrun_pct","op":"gt","value":"20"}
      ]},
      "metrics":["count","sum:actual_profit","distinct:customer"]
    }
  },
  "page": 1, "limit": 25
}
```

- 今年按机构当地建单日，承接的历史票沿用原建单日。国别采用起运地和目的地的位置代码。已取消单票排除。
- 实际毛利率采用已开未税收入减已开未税成本后的差额除以收入。收入须为正，收支两侧齐备并完成开账。冲减单调整有效金额与税额，作废及代收代付不计。经营报表中仍保留单独的预计毛利口径。
- 目的地超支率用目的地应付实际未税额减去对应原预估，再除以原预估。财务需明确标记发生环节。未分类应付、手工开票缺原预估、未入账或无有效基数都不能当作零。阈值按计算值严格比较。
- `population = matched + missing + excluded`。当所有条件必须成立且一项已确定不符时归入排除。任一条件成立即可时，确定命中优先。其余没有充分证据的样本另列，`sample: "missing"` 可逐页回查。每种缺失原因按票去重，一票可能缺多项。
- `digest` 关联机构、角色、定义、当日口径、已复核汇率依据、全量结果与来源。带上它翻页或使用 `export: "xlsx"` 下载命中、缺失、汇总与定义。数据变化时返回 409，刷新后重新核对。

## 组合和时间

- `where` 支持 `all`、`any`、`not`，比较、子串、区间、包含列表、存在或缺失以及相对日期。正向关联使用 `customer.terms_days`。逆向存在性采用 `{"related":"documents","via":"shipment","where":{"field":"kind","op":"eq","value":"pod"},"exists":false}`。只有直接外键可用于逆向检查，有多条关系时须给出 `via`。
- 原文 `{"text":"订单号"}` 包括邮件正文、来往邮件、附件、单证已提取文字及指纹对应的识别片段。部分识别结果只作命中依据，全文不可读且无命中时列为缺证。历史搜索只用所选版次内的字段。
- `{"changed":{"field":"reference","from":"2026-01-01"}}` 检查已留存的变更，`{"event":{"action":"charge","until":"2026-12-31"}}` 核对审计发生时间。日期按机构日，具体时刻必须带时区。历史 `as_of` 在现有访问范围内按当天结束或确切时刻重建。缺有效版本时列缺证，动态入账和计划等无法还原的历史组合明确拒绝。
- 支持 `count` 与 `sum`、`avg`、`min`、`max`、`distinct`、`present`、`missing`、布尔 `rate` 后接字段名。分币种、分计费基准汇总，返回样本和缺失数。计算列定义含 `key`（以 `calc_` 开头）、`title`、`left`、`right`、`op`（add、subtract、multiply、ratio、change_pct），按单位相容性和分母检查。禁止表达式脚本和自由 SQL。

## 视图与工作台

在「业务视图」选择标准对象。可以向侧栏说「打开空运出口单票，只显示编号、目的地、毛重」，手动调整列序，再说「按目的地分组，汇总毛重，用柱状图展示」。点选一个分组可钻取明细，表格可在窄屏改为卡片。直接核对图表所用单位，任何分币种统计都可逐币种切换。选中和高亮沿用当前页顺序，展开每行可核对依据。

保存时默认仅本人可见。可选业务团队，主管还可以共享至本机构具备相应数据权限的岗位。共享包含查询定义和布局，排除个人对话、草稿和勾选。变更范围要重新确认。保存人、团队、人事和业务字段权限每次读取都重查。收回共享后，相关旧任务隐藏受限内容。使用「加入工作台」或「固定到工作台」把自己的入口加入运营总览。

日常打开时重跑定义。勾选「保留当时结果」会将完整命中、缺证行、分组和依据写入原件库，按版本、授权范围和 SHA-256 核对。快照页面独立列示今天重新运行同一版定义时新增、离开和有变动的记录数。展开一行可比较当时字段和当前字段。原快照不会因以后扩大共享范围自动公开。已经过期处置、来源校验失败或无权访问时，不能将当前记录冒充留存结果。

接口包括 `GET /api/views/library/`、`GET /api/views/library/{uid}/` 和按版本 `?snapshot=1`。创建或更新用 `POST /api/views/library/`，提交明确的 `action`、`title`、`view`、`digest`、`audience`、可选 `team`、`keep`、`pinned`、`confirm`。已有视图还要提交 `uid` 和 `If-Match`。保存时重核全量结果指纹。固定和归档分别用 `pin`、`archive`。目录不包含个人筛选值。
