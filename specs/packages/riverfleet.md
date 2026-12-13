<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# riverfleet: 内河码头与船驳组合

## 意图

依托经双人核实的码头、船舶与承运合同安排内河商业运力。

## 外部行为

### riverfleet-1

当操作登记内河码头时，系统应按运营网络与站码保留地点、时区、装卸与接驳范围、货类及衔接时间。

### riverfleet-2

当调度登记船舶时，系统应区分本地登记机关和欧洲内河船舶识别号，核对唯一性、使用期、权属及商用能力。

### riverfleet-3

当经办人以外的主管核实有效资料时，系统应启用或退回记录并跟踪船舶授权期限。

### riverfleet-5

当调度登记船组时，系统应按承运人凭据区分独立自航和拖推组合，核对每艘船舶及合同覆盖期。

### riverfleet-6

当主管核实船组时，系统应按承运人给定的上限及逐船能力限制组合商载，船舶暂停期间禁止新增运力安排。

### riverfleet-7

当主管注销船组或船舶时，系统应保留历史依据并保护未解除的引用。

## 验证

### riverfleet-4

集成测试应验证码头范围 [[riverfleet-1](#riverfleet-1)]、船号与商载 [[riverfleet-2](#riverfleet-2)] 和独立审批与提醒 [[riverfleet-3](#riverfleet-3)]。

### riverfleet-8

集成测试应验证船组构成与有效期 [[riverfleet-5](#riverfleet-5)]、商载和暂停 [[riverfleet-6](#riverfleet-6)] 及解除顺序 [[riverfleet-7](#riverfleet-7)]。
