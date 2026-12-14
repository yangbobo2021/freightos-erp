<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# contractcost: 合同采购与供应商账单核对

## 意图

让财务人员按承运分配时的采购承诺核对应付来源，分清预留、已记成本、实际账单和冲销的影响。

## 外部行为

### contractcost-1

当有权成员复核已确认的承运分配时，系统应按实际预留与供应商分列原始买价、必收服务、采购估算、当前货量差异和占用状态。

### contractcost-2

当查找已有采购费用时，系统应仅以本机构、同一票货、同一供应商及同一币种的有效应付为候选，排除代付、转入余额和已关联其他分配的费用。

### contractcost-3

当系统推荐匹配时，系统应标明项目、金额与来源依据，对多种可能保留选择并禁止自动登记。

### contractcost-5

当财务确认使用已有应付时，系统应复核决策、供应商、全部候选和操作权限，保留确认时所选的单笔或多笔费用及差异依据。

### contractcost-6

当财务明确要求补记尚无候选的采购估算时，系统应核实已有订舱、货量、有效占用及相关费用，按合同明细登记带来源的预估应付，保留另行组单和复核步骤。

### contractcost-7

当财务解除关联或原计费凭据变动时，系统应保留历史、撤回理由与实际凭据状态，不因解除关联修改原费用、账单或收付。

### contractcost-9

当主管核对分配采购差异时，系统应按确认时间、计划或实际出发日期分析采购估算、已关联预估、已核实账单、差额、未清与退还记录，隔离币种与岗位。

### contractcost-10

当有权成员查看采购偏差时，系统应只对全部关联费用已实际开账且未退还的供应商组合计算实际减计划，单独标识未齐账、冲销和异常。

### contractcost-11

当授权人员向助手询问合同采购情况时，系统应复用运营分析的口径，提供当前范围、原始单票和采购依据。

### contractcost-13

当有权人员查看应付或核对签收后的遗漏时，系统应从应付、计费核对及助手指向相应分配依据，提示未齐账、实际偏差与退还后保留的成本，避免将提示当作收费凭据。

## 验证

### contractcost-4

集成测试应验证采购估算与服务分组 [[contractcost-1](#contractcost-1)]、候选隔离 [[contractcost-2](#contractcost-2)] 和歧义处理 [[contractcost-3](#contractcost-3)]。

### contractcost-8

集成测试应验证多人竞争和过期重验 [[contractcost-5](#contractcost-5)]、去重与新增估算 [[contractcost-6](#contractcost-6)]、解除关联与凭据变化 [[contractcost-7](#contractcost-7)]。

### contractcost-12

集成测试应验证取数与权限 [[contractcost-9](#contractcost-9)] 及部分、完整、冲销和退还的差额口径 [[contractcost-10](#contractcost-10)]，系统测试应覆盖按供应商核对并追问来源 [[contractcost-11](#contractcost-11)]。

### contractcost-14

集成测试应验证跨页面关联、冲销和问答口径 [[contractcost-13](#contractcost-13)]。
