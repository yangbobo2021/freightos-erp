<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# riveralerts: 内河箱务授权与预报

## 意图

在装卸之前核对箱权、码头最新状态和实际预报回执。

## 外部行为

### riveralerts-1

当整箱或空箱配载确认时，系统应按每一程的提箱与送箱自动生成关联实箱、访问号和承运人的记录。

### riveralerts-2

当操作登记提送指定时，系统应核实委托方或箱东的指定依据、承运人和授权期，并保留撤回记录。

### riveralerts-3

当操作查询码头状态时，系统应核对查询与返回的对应关系，标注快照时间和有效上限并在负面结果时跟进。

### riveralerts-5

当操作登记外部预报时，系统应核对有效授权及状态并按回执匹配实箱、访问和消息号。

### riveralerts-6

当操作办理撤回或再次预报时，系统应保留各版处理历史，未完成撤回时不得释放配载。

### riveralerts-7

当现场办理提送时，系统应按实绩时间核对受理、时段、授权及最新状态并保留实际使用凭据。

### riveralerts-9

当操作按航次导出核对表并上传码头事件时，系统应在预览中核对站序、箱号、访问号与回执时间。

### riveralerts-10

当操作确认批量事件时，系统应复算版本并整体写入或整体拒绝。

## 验证

### riveralerts-4

集成测试应验证逐箱建档 [[riveralerts-1](#riveralerts-1)]、授权撤回 [[riveralerts-2](#riveralerts-2)] 和查询快照 [[riveralerts-3](#riveralerts-3)]。

### riveralerts-8

集成测试应验证预报与受理 [[riveralerts-5](#riveralerts-5)]、撤回和重报 [[riveralerts-6](#riveralerts-6)] 及实绩拦截 [[riveralerts-7](#riveralerts-7)]。

### riveralerts-11

集成测试应验证批量交换 [[riveralerts-9](#riveralerts-9)] 与版本冲突和回滚 [[riveralerts-10](#riveralerts-10)]。
