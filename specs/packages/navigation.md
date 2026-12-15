<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->
# navigation: 岗位导航

## 意图

让货代员工在当前岗位快速进入主要工作，随时确认所在机构和当前业务。

## 外部行为

### navigation-1

当有对应授权的成员打开员工工作台时，主导航首组应直接提供智能作业、业务账单与分析入口。

### navigation-2

当岗位不能查看经营数据时，主导航应仅提供获授权的运营报表及工作入口，不显示账单。

### navigation-3

当同事打开一张账单、批量制单或其他费用作业时，导航应指明所属业务并保留回到列表的入口。

### navigation-5

当成员在窄屏收起菜单时，菜单项应退出键盘访问范围，打开时应允许使用键盘定位、关闭菜单并返回工作区。

### navigation-6

当成员进入已在列表显示范围之外的业务时，主导航应在展开时显示当前入口。

### navigation-8

成员切换机构时应能在当前屏幕内查到并进入任一获授权机构，长列表应可按名称或机构代码检索，显示各机构的岗位。

## 验证

### navigation-4

系统测试应在桌面和窄屏分别核对常用入口 [[navigation-1](#navigation-1)]、岗位差异 [[navigation-2](#navigation-2)] 和当前业务标识 [[navigation-3](#navigation-3)]。

### navigation-7

系统测试应核对键盘收放和窗口宽度变化 [[navigation-5](#navigation-5)] 及长菜单当前项定位 [[navigation-6](#navigation-6)]。

### navigation-9

系统测试应在窄屏核对长列表末项、名称与代码检索、键盘退出和重新打开的机构 [[navigation-8](#navigation-8)]。
