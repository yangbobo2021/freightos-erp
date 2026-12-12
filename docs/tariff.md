<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# 按商品、法域和方向管理归类

从 **报关与归类 → 税则版本** 录入经授权的目录。管理员、主管、关务可登记，另一位管理员或主管核对原始资料、适用期及替换影响。审计可查阅。所有归类都是本企业的核验记录，官方裁定需要另附文号、适用商品和有效期。有关跨境编码差异见 [Trade.gov 对 HS 和美国进出口编码的说明](https://www.trade.gov/harmonized-system-hs-codes)。以英国为例，还须核对 [HMRC 商品编码及附加码要求](https://www.gov.uk/guidance/using-commodity-codes-and-related-additional-codes-in-the-customs-declaration-service)。

## 资料来源

网页接收 2,000,000 字节以内的 UTF-8 CSV，每行一项，首行使用以下列名。`usable` 为 1 的具体税号可送审，为 0 的目录节点仅用于研究。保留前导零，目录节点的上级描述写入 `hierarchy`。上传前在源系统核对许可、例外和有效期。

```csv
code,description,hierarchy,unit,usable,note
```

后台命令最多接收 64 MiB、十万个编号。提供授权文件的本机路径。下面的参数从操作环境取得，时间范围需要实际核定，不能用下载时间代替。所有方式均只生成待审记录。

```sh
.venv/bin/python manage.py sync_tariff --csv "$FILE" \
  --code "$SCHEDULE" --jurisdiction "$COUNTRY" --source "$AUTHORITY" \
  --flow import --edition "$EDITION" --workspace "$ORG_ID" --actor "$USER_ID" \
  --valid-from "$START" --valid-until "$END" --evidence "$REVIEW_BASIS"
```

- 美国进口可把上面的 `--csv`、`--code`、`--jurisdiction` 替换成 `--hts-json "$ARCHIVE"`。使用 [USITC HTS 归档](https://www.usitc.gov/harmonized_tariff_information/hts/archive/list) 中的 JSON。解析缩进、无编号中间层、品目、单位、脚注数和原行号。保留原始压缩副本及 SHA-256。十位记录列入候选范围，具体措施和脚注须回到原件复核。`--actor` 填有权限的用户名。
- 英国按单条核对时，把 `--csv`、`--code`、`--jurisdiction` 和 `--source` 替换成 `--uk-code "$COMMODITY"`。只向 [UK Trade Tariff](https://www.api.gov.uk/hmrc/gov-uk-trade-tariff-api/) 查询手工指定的十位税号，按流向索引返回的措施**类型**。不发送客户、商品说明或单票数据。按[服务说明](https://hub.trade-tariff.service.gov.uk/)核对数据使用限制及地域适用性。本查询使用 UK 路径，不能推定适用于其他税区。

本地隔离验证使用 [USITC 2026 Revision 24](https://www.usitc.gov/2026_hts_revision_24) JSON 和英国公开税号查询。前者导入 29,875 条有编号的记录，其中 19,949 条为十位记录。另有合成样本回归失败分支。公开仓库不包含这批原始数据，使用者自行选择有权使用的版本。

## 归类、复核与纠正

1. 在 **商品归类** 选择“按商品找税号”，也可从属性检索。确认货主、原产地、货类、SKU、用途、组成、工艺、流向与申报地。
2. 当前公司内的适用目录按 BM25 排序，中文按相邻双字检索。另用词频和逆文档频率比较该货主、该货类、该方向及法域最近 1,500 份有效核定，包含仍有效的同款现行核定。最多取 12 个邻近案例，每个候选显示最多 4 个。排序分用于本次相对比较，没有校准为归类正确率。仅有材质共性时可能不推荐。没有跨语言自动翻译。
3. 核实当地条文、商品实物和既有裁定。相同 SKU 和原产地的其他市场结论用于对照。复核时可修正首选结果，写明原因。曾经改判的案例会出现在下一次检索的依据中。没有候选也可自行选取本地具体品目。
4. 独立复核后方可绑定到货项。选择“同时更新货项原编码”会受单票、航空作业、订单批次及装箱等锁定限制。关闭此项可保留原始字段，分别记录出口、进口核定。历史结果和原始编码仍可查阅。
5. 核定替换、撤销或目录撤换会为受影响的未结单票建立重核任务。核实并重新关联，或解除原关联。系统按使用日期核验有效期，过期即停止使用。请在生效日前安排新资料的复核。对于欧盟裁定，还须查核 [EBTI 官方信息](https://taxation-customs.ec.europa.eu/online-services/online-services-and-databases-customs/european-binding-tariff-information-ebti_en)。
