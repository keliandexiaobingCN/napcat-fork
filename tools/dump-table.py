#!/usr/bin/env python3
"""dump-table.py — 提取 napcat.mjs 两张偏移表的完整数据并分析 delta 序列

用法:
  python dump-table.py <napcat.mjs>              # 打印 SG 表 linux arm64 全序列
  python dump-table.py <napcat.mjs> --delta      # 打印相邻版本 delta 与 delta 增量
  python dump-table.py <napcat.mjs> --table QAe  # 换表
"""
import io
import re
import sys


def extract_table(src, varname):
    """从 `const <varname> = {` 切到配对的 `}`，返回 {key: {send: int, recv: int}}"""
    i = src.index("const %s = {" % varname)
    start = src.index("{", i)
    depth = 0
    end = None
    for j in range(start, len(src)):
        c = src[j]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                end = j + 1
                break
    seg = src[start:end]

    out = {}
    # 形如 "3.2.35-54395-arm64": { send: "4AF347C", recv: "184D568" }
    for m in re.finditer(
        r'"([0-9][^"]*?)"\s*:\s*\{\s*(?:send|recv)\s*:\s*"([0-9A-Fa-f]+)"\s*,\s*(?:send|recv)\s*:\s*"([0-9A-Fa-f]+)"\s*\}',
        seg,
    ):
        key = m.group(1)
        a, b = int(m.group(2), 16), int(m.group(3), 16)
        # 判定哪个是 send：跟 key 一起看没意义，改用"字面顺序"
        # 直接再抠一次原始片段
        frag = m.group(0)
        order = re.findall(r"(send|recv)\s*:\s*\"([0-9A-Fa-f]+)\"", frag)
        d = {}
        for name, val in order:
            d[name] = int(val, 16)
        if "send" in d and "recv" in d:
            out[key] = d
    return out


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    src = io.open(sys.argv[1], encoding="utf-8").read()

    table = "SG"
    if "--table" in sys.argv:
        table = sys.argv[sys.argv.index("--table") + 1]

    t = extract_table(src, table)
    if not t:
        raise SystemExit("表 %s 没提取到任何条目" % table)

    # 只留 linux arm64
    keys = [k for k in t if k.endswith("-arm64") and k.startswith("3.")]
    keys.sort(key=lambda k: int(k.split("-")[1]))

    print("表 %s : linux arm64 共 %d 条\n" % (table, len(keys)))
    print("%-22s %-12s %-12s" % ("version", "send", "recv"))
    for k in keys:
        print("%-22s 0x%-10X 0x%-10X" % (k, t[k]["send"], t[k]["recv"]))

    if "--delta" not in sys.argv:
        return

    print("\n相邻版本位移：")
    print("%-22s %-12s %-12s %-12s %-12s" %
          ("from -> to", "d_send", "d_recv", "dd_send", "dd_recv"))
    prev = None
    prevd = None
    for k in keys:
        if prev is None:
            prev, prevd = k, None
            continue
        ds = t[k]["send"] - t[prev]["send"]
        dr = t[k]["recv"] - t[prev]["recv"]
        if prevd:
            dds = ds - prevd[0]
            ddr = dr - prevd[1]
        else:
            dds = ddr = None
        print("%-22s %-12s %-12s %-12s %-12s" % (
            "%s->%s" % (prev, k),
            "%+d" % ds, "%+d" % dr,
            "%+d" % dds if dds is not None else "-",
            "%+d" % ddr if ddr is not None else "-",
        ))
        prev = k
        prevd = (ds, dr)


if __name__ == "__main__":
    main()
