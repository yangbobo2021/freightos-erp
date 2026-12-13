<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# oceanadvice: 海运代理预报与接载

## 意图

让目的港代理按实收预报与上游凭据衔接船务和提货，保留各方的责任边界。

## 外部行为

### oceanadvice-1

当目的港经办人收到代理预报时，系统应按实际主单、船期及代理确认，核对 CSV 或单工作表 Excel 中的客户、单票、分单、装载单元和件重体积。

### oceanadvice-2

当一份分单分装多箱或多份分单同处一箱时，系统应按单票、货物明细和装载单元分别核对清单，阻止整拼属性、箱型、箱封及合计冲突。

### oceanadvice-3

当预报包含直单或非集装箱货物时，系统应允许分别凭主单或真实批次登记，保留唯一归属。对非集装箱的实测零体积，系统应允许按件数和重量核对，并保持整箱和拼箱的正体积要求。

### oceanadvice-5

当经办人预览预报时，系统应区分将新增、复用及可能重复的单票，展示原始清单摘要和各装载单元的核对结果。

### oceanadvice-6

当经办人确认预报时，系统应重新核对原件、客户、报价、单票、货物和箱号，并在同一事务中保存集运、订舱来源、单票、清单及经办依据。

### oceanadvice-7

在登记代理预报时，系统不得生成虚构的本地订舱申请、可售舱位、核实总重、装船、清关或放行记录。

### oceanadvice-8

当操作岗位查阅预报原件时，系统应按公司权限和登记摘要核对下载内容。

### oceanadvice-10

当目的港收到上游已装船证明时，系统应按清单分箱核对船名航次、封志、货量及上游交接依据，并沿用适用的货物及申报检查。

### oceanadvice-11

当核对订舱资料或修订船期时，系统应将代理预报与本地申请分别追溯，保留原件和书面修订依据。

### oceanadvice-12

当确认预报错误且尚未发生装运及下游作业时，系统应按权限留存撤销依据并释放原有装载单元，保留既有单票业务。

## 验证

### oceanadvice-4

集成测试应验证新建和复用单票 [[oceanadvice-1](#oceanadvice-1)]，跨箱及跨票清单 [[oceanadvice-2](#oceanadvice-2)]，直单和非箱货 [[oceanadvice-3](#oceanadvice-3)]。

### oceanadvice-9

系统测试应验证预览分类 [[oceanadvice-5](#oceanadvice-5)]、提交前变化阻断与整批写入 [[oceanadvice-6](#oceanadvice-6)]、业务事件边界 [[oceanadvice-7](#oceanadvice-7)] 以及授权下载 [[oceanadvice-8](#oceanadvice-8)]。

### oceanadvice-13

集成测试应验证上游证据及次序 [[oceanadvice-10](#oceanadvice-10)]、书面修订 [[oceanadvice-11](#oceanadvice-11)] 和撤销限制 [[oceanadvice-12](#oceanadvice-12)]。
