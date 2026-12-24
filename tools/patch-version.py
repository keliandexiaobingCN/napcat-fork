#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch-version.py —— 改 napcat.mjs 里对外显示的版本号。

改两处，都做唯一性断言：

  1. 核心版本常量 Vu              默认 "4.18.42"
     -> 新版本号（不带 v）
     它是全包版本号的唯一来源：/GetNapCatVersion、OneBot app_version、
     sw_template 的 {{VERSION}}、启动日志 "[Core] NapCat.Core Version: "、
     PacketBackend 报错里的 releases/tag/v${Vu}。
     必须保持 semver 纯数字，否则文件开头 Yw(Vu) 的解析会走 fallback。

  2. Ke.NapCatVersion 的初值     默认 NapCatVersion: Vu
     -> 自定义字符串（WebUI 关于页 "Core xxx" 直接显示这个）
     WebUI 走 /GetNapCatVersion -> pe.GetNapCatVersion() -> Ke.NapCatVersion。

用法:
  python tools/patch-version.py <in.mjs> <out.mjs> \
         --version 4.18.50 \
         --webui "v4.18.50由小兵打补丁推出可能存在问题"

不给 --webui 就只改核心版本常量。
"""

import argparse
import sys

CORE_OLD = b'typeof uQ < "u" && "4.18.42"'
CORE_NEW_FMT = 'typeof uQ < "u" && "%s"'

WEBUI_OLD = b'NapCatVersion: Vu,'
WEBUI_NEW_FMT = 'NapCatVersion: "%s",'

MARK_SEMVER = "0123456789."


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--version", required=True, help="核心版本号，纯数字三段，如 4.18.50")
    ap.add_argument("--webui", default=None, help="WebUI 显示字符串；不填则沿用 Vu")
    a = ap.parse_args()

    ver = a.version.strip()
    if ver.startswith("v"):
        ver = ver[1:]
    if not ver or any(c not in MARK_SEMVER for c in ver) or ver.count(".") != 2:
        sys.exit("ERROR: --version 必须是三段纯数字 semver，如 4.18.50")

    data = open(a.src, "rb").read()
    orig_len = len(data)

    n_core = data.count(CORE_OLD)
    if n_core != 1:
        sys.exit(f"ERROR: 核心版本锚点出现 {n_core} 次（应为 1）")
    new_core = (CORE_NEW_FMT % ver).encode()
    data = data.replace(CORE_OLD, new_core, 1)
    print(f"  core  Vu = \"{ver}\"          ({len(CORE_OLD)} -> {len(new_core)} 字节)")

    if a.webui is not None:
        wv = a.webui.strip()
        if not wv:
            sys.exit("ERROR: --webui 不能为空")
        if '"' in wv or "\\" in wv:
            sys.exit('ERROR: --webui 不能包含 " 或 \\')
        n_web = data.count(WEBUI_OLD)
        if n_web != 1:
            sys.exit(f"ERROR: WebUI 锚点出现 {n_web} 次（应为 1）")
        new_web = (WEBUI_NEW_FMT % wv).encode()
        data = data.replace(WEBUI_OLD, new_web, 1)
        print(f"  webui Ke.NapCatVersion = \"{wv}\"")
        print(f"        ({len(WEBUI_OLD)} -> {len(new_web)} 字节)")

    # 复核：写入后的值能读回来
    if new_core not in data:
        sys.exit("ERROR: 复核失败，核心版本未写入")
    if a.webui is not None and new_web not in data:
        sys.exit("ERROR: 复核失败，WebUI 版本未写入")

    open(a.dst, "wb").write(data)
    print(f"写入 {a.dst} ({len(data)} 字节, {orig_len} -> {len(data)})")

    # CRLF 自检：napcat.mjs 必须是纯 LF
    if b"\r\n" in data:
        sys.exit("ERROR: 输出里出现 CRLF，原文件是纯 LF")


if __name__ == "__main__":
    main()
