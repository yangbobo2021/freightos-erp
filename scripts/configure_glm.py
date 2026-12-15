#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Save or remove the local, training-only standard API key. Never send it here."""

import argparse
import getpass
import os
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portfold.local_glm import configured, store  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--remove", action="store_true")
    options.add_argument("--status", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    path = configured()
    if args.status:
        print(
            "本机已保存智谱标准测试凭据，尚需核对连接与机构授权。"
            if path
            else "尚未保存智谱标准测试凭据。"
        )
        return
    if not sys.stdin.isatty():
        raise SystemExit("请在本机交互式终端运行，不能从命令行或管道传入密钥。")
    print("港序 · 智谱 GLM-5.3-Flash · 仅供本机培训空间使用")
    if args.remove:
        if path and input("移除本机测试凭据？输入 REMOVE 确认 ").strip() == "REMOVE":
            path.unlink()
            print("已移除。请重启本机服务以清除已加载的密钥。")
        return
    print("请使用智谱开放平台的标准 API Key，标准调用可能产生费用。")
    print("本工具只保存到当前用户的私有目录，不联网，不启用机构。")
    print("不要使用 Coding Plan 专用密钥。按 Ctrl+C 可以取消。")
    if path and input("已有密钥，输入 REPLACE 确认替换 ").strip() != "REPLACE":
        raise SystemExit("已保留原配置。")
    warnings.simplefilter("error", getpass.GetPassWarning)
    value = getpass.getpass("粘贴标准 API Key 后按回车（输入时不显示字符） ")
    store(value)
    print("已保存。重新启动本机服务后可在培训空间启用。保存成功不代表已验证模型。")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        raise SystemExit("未保存。请在支持隐藏输入的终端操作。") from None
    except (OSError, ValueError):
        raise SystemExit("未保存。请检查私有目录权限，确保仅输入完整的单行标准密钥。") from None
