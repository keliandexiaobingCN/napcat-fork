#!/usr/bin/env python3
"""table-invariants.py — 检查 NapCat 偏移表里 send/recv 的关系是否稳定

思路：若 send 与 recv 在源码里相邻或成对出现，则 (recv - send) 或二者
在 .text 中的「相对百分比位置」可能跨版本稳定；若稳定，可用新 .text
的尺寸反推新偏移。

用法: python table-invariants.py <napcat.mjs> [--table QAe]
"""
import io
import re
import sys

sys.path.insert(0, __file__.rsplit("\\", 1)[0].rsplit("/", 1)[0])


def extract(src, varname):
    i = src.index("const %s = {" % varname)
    start = src.index("{", i)
    depth = 0
    end = None
    for j in range(start, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                end = j + 1
                break
    seg = src[start:end]
    out = {}
    for m in re.finditer(r'"([0-9][^"]*?)"\s*:\s*\{([^}]*)\}', seg):
        key = m.group(1)
        d = {}
        for name, val in re.findall(r"(send|recv)\s*:\s*\"([0-9A-Fa-f]+)\"", m.group(2)):
            d[name] = int(val, 16)
        if "send" in d and "recv" in d:
            out[key] = d
    return out


def main():
    src = io.open(sys.argv[1], encoding="utf-8").read()
    table = "SG"
    if "--table" in sys.argv:
        table = sys.argv[sys.argv.index("--table") + 1]
    t = extract(src, table)
    keys = sorted([k for k in t if k.endswith("-arm64") and k.startswith("3.")],
                  key=lambda k: (k.split("-")[0], int(k.split("-")[1])))

    print("== %s  linux arm64  %d 条 ==" % (table, len(keys)))
    print("%-22s %-12s %-12s %-12s" % ("version", "send", "recv", "recv-send(dec)"))
    prev = None
    rows = []
    for k in keys:
        s, r = t[k]["send"], t[k]["recv"]
        d = r - s
        rows.append((k, s, r, d))
        print("%-22s 0x%-10X 0x%-10X %d" % (k, s, r, d))

    # 相邻版本 send/recv 位移比值
    print("\n== 相邻版本位移 ==")
    print("%-40s %-12s %-12s %-8s" % ("transition", "d_send", "d_recv", "ratio"))
    for i in range(1, len(rows)):
        k0, s0, r0, _ = rows[i - 1]
        k1, s1, r1, _ = rows[i]
        ds, dr = s1 - s0, r1 - r0
        if dr:
            print("%-40s %+12d %+12d %8.3f" % (
                "%s -> %s" % (k0.split("-")[0] + "-" + k0.split("-")[1],
                              k1.split("-")[0] + "-" + k1.split("-")[1]),
                ds, dr, ds / dr))
        else:
            print("%-40s %+12d %+12d %8s" % (
                "%s -> %s" % (k0, k1), ds, dr, "inf"))


if __name__ == "__main__":
    main()
