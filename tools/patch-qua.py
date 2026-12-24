#!/usr/bin/env python3
"""修复 NapCat 的 QUA 畸形 + 内置 3.2.36 AppId/QUA。

缺陷 1: getQUAFallback() 拼出的 QUA 缺 `NQ_` 段，且 getFullQQVersion() 含 build 后缀时
        会得到 `V1_LNX_3.2.36-55173_55173_GW_B`（一版两写），真实客户端为
        `V1_LNX_NQ_3.2.36_55173_GW_B`。此 QUA 会经 initWithDeskTopConfig({qua}) 进入内核上报。
缺陷 2: gse 表无 3.2.36-55173 行，只能走 major.node 提取（依赖私有魔数，MQ 路径已失效），
        并打日志「当前版本Appid未内置」。

用法: patch-qua.py <in.mjs> <out.mjs> [--appid N] [--ver 3.2.36-55173] [--arch arm64]
"""
import sys, re, argparse, json, pathlib

ROW_ANCHOR_OLD = '"3.2.34-53644-arm64": { appid: 537391665, qua: "V1_LNX_NQ_3.2.34_53644_GW_B" }'

QUA_OLD = '''getQUAFallback() {
    const e = {
      win32: `V1_WIN_${this.getFullQQVersion()}_${this.getQQBuildStr()}_GW_B`,
      darwin: `V1_MAC_${this.getFullQQVersion()}_${this.getQQBuildStr()}_GW_B`,
      linux: `V1_LNX_${this.getFullQQVersion()}_${this.getQQBuildStr()}_GW_B`
    };
    return e[_4] ?? e.win32;
  }'''

QUA_NEW = '''getQUAFallback() {
    const e = String(this.getFullQQVersion()), n = e.split("-")[0], r = this.getQQBuildStr() ?? e.split("-")[1] ?? "0", i = {
      win32: `V1_WIN_NQ_${n}_${r}_GW_B`,
      darwin: `V1_MAC_NQ_${n}_${r}_GW_B`,
      linux: `V1_LNX_NQ_${n}_${r}_GW_B`
    };
    return i[_4] ?? i.win32;
  }'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--appid", default="537404843")
    ap.add_argument("--ver", default="3.2.36-55173")
    ap.add_argument("--arch", default="arm64")
    a = ap.parse_args()

    s = pathlib.Path(a.src).read_text(encoding="utf-8")
    orig_len = len(s)
    report = []

    # --- 缺陷 1: QUA 拼接 ---
    if QUA_OLD in s:
        s = s.replace(QUA_OLD, QUA_NEW, 1)
        report.append("QUA 拼接已修复 (补 NQ_ + 去掉版本串内的 build 后缀)")
    elif QUA_NEW in s:
        report.append("QUA 拼接已是修复版，跳过")
    else:
        sys.exit("FAIL: getQUAFallback 原文不匹配，请重新核对")

    # --- 缺陷 2: gse 表内置版本 ---
    # 注意: SG/QAe 表里也有 "3.2.36-55173-arm64" 键（send/recv），必须只在 gse 表区间内查重
    gstart = s.find("const gse = {")
    if gstart < 0:
        sys.exit("FAIL: 找不到 const gse 表")
    gend = s.find("};", gstart)
    gse_body = s[gstart:gend]
    key = f"{a.ver}-{a.arch}"
    if f'"{key}"' in gse_body:
        report.append(f"gse 已含 {key}，跳过")
    else:
        major_ = a.ver.split("-")[0]
        build = a.ver.split("-")[1]
        plat = {"win32": "WIN", "darwin": "MAC", "linux": "LNX"}.get(
            "linux" if a.arch in ("arm64", "x64") else "win32", "LNX")
        row = (f',\n  "{key}": {{ appid: {a.appid}, '
               f'qua: "V1_{plat}_NQ_{major_}_{build}_GW_B" }}')
        if ROW_ANCHOR_OLD not in gse_body:
            sys.exit("FAIL: gse 表锚点不匹配，请重新核对")
        s = s[:gend] + row + s[gend:]
        report.append(f"gse 新增 {key} (appid={a.appid})")

    # 关键: 必须显式 newline="\n"，否则 Path.write_text 在 Windows 上会把 8 万多行全转成 CRLF
    with open(a.dst, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(s)

    print(f"in  = {a.src}  ({orig_len} bytes)")
    print(f"out = {a.dst}  ({len(s)} bytes, delta {len(s)-orig_len:+d})")
    for r in report:
        print("  •", r)


if __name__ == "__main__":
    main()
