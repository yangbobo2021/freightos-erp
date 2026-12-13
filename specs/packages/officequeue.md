<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# officequeue: 交接待办与关联查询

## 意图

让两地直接从工作台和单票定位剩余责任，避免错把交接完成当作整票完成。

## 外部行为

### officequeue-1

当存在尚未核准的机构交接时，系统应只向有权且非本稿编制人的主管提示发布复核，向收方隐藏未发布的内容。

### officequeue-2

当交接发布时，系统应按两地分别提示接收新版、处理退回、入档待收原件、登记回执和核对回传，区分本地责任与对方进度。

### officequeue-3

当授权、交单版本或处置结果发生变化时，系统应移除不可再执行的待办并保留已交付事实的本地核对入口。

### officequeue-5

当有权人员查看单票时，系统应按本站关联分别展示收发记录和历史版本，并可直达交接明细及按当前单票过滤的收发件箱。

### officequeue-6

当员工搜索交接时，系统应允许通过本地单票号查询收件记录，禁止根据收方内部单票号在发方反查。

## 验证

### officequeue-4

集成测试应验证独立复核 [[officequeue-1](#officequeue-1)]、收发双方待办切换 [[officequeue-2](#officequeue-2)] 和版本变更与失效处理 [[officequeue-3](#officequeue-3)]。

### officequeue-7

系统测试应从两地单票访问对应版本 [[officequeue-5](#officequeue-5)] 并校验本地搜索边界 [[officequeue-6](#officequeue-6)]。
