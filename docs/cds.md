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
