<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# seaprogress: 海运整票进度与实船动态

## 意图

让货代按一次实际航次事实处理整批业务，保留每票和每箱独立的责任记录。

## 外部行为

### seaprogress-1

当操作人员核对海运整票进度时，系统应按现有承运回执和逐箱交接时刻列出下一步可确认的订舱或装载节点。

### seaprogress-2

当核对多箱单票时，系统应在已分配的所有货量具备相应凭据后，采用最晚一箱的交接日期。

### seaprogress-3

如果单票需要清关、目的地放行、签收或结案，则系统应将这些节点留给有权人员独立办理。

### seaprogress-5

当操作人员登记实际开航或到港时，系统应按本票所属的船名航次、地点、时间和承运凭据核对本批所有有效单票。

### seaprogress-6

当船舶实际到港且符合单票条件时，系统应允许先登记到港，仍应逐箱保留卸船、提离和点收等后续操作。

### seaprogress-7

如果承运时刻与现有装卸、航次或单票事实冲突，则系统应阻止登记。

### seaprogress-9

当经办人预览批量节点时，系统应列出关联单票和对应凭据，在确认前保持业务记录不变。

### seaprogress-10

当同一有权经办人确认方案时，系统应重新核对授权和各单据的进度、版本与依据，按单票规则在同一事务记录节点和工作流任务。

### seaprogress-12

当水运订舱已到港或已结案但缺少实船回执时，有权人员应能按原订舱补记与全部有效单票同日的回执，保留原单票、装卸、任务、财务记录和结案状态。

### seaprogress-13

当后补实船凭据时，系统应在确认前明确仅补充航次事实，并按时刻核对实际开航早于实际到港，无论先登记哪一份回执。

## 验证

### seaprogress-4

集成测试应验证承运确认及岗位权限 [[seaprogress-1](#seaprogress-1)]、多箱日期及数量 [[seaprogress-2](#seaprogress-2)] 和独立步骤 [[seaprogress-3](#seaprogress-3)]。

### seaprogress-8

系统测试应验证开航核实 [[seaprogress-5](#seaprogress-5)]、到港和卸船分离 [[seaprogress-6](#seaprogress-6)] 及时序问题 [[seaprogress-7](#seaprogress-7)]。

### seaprogress-11

集成测试应验证预览的只读性 [[seaprogress-9](#seaprogress-9)] 和并发变更拦截、权限与事务一致性 [[seaprogress-10](#seaprogress-10)]。

### seaprogress-14

集成测试应核对多票到港与结案后补证、原始记录保留及重复拦截 [[seaprogress-12](#seaprogress-12)]，系统测试应检查确认提示和按任意顺序补证时的时序限制 [[seaprogress-13](#seaprogress-13)]。
