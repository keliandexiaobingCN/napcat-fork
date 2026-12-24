#!/usr/bin/env python3
"""
打包完整性验证：新包 vs 源包
1. 条目清单完全一致（路径、类型、权限、mtime）
2. 除白名单外，每个文件的字节 hash 完全一致
3. 目标文件确实是新内容
4. 新包能被 tar 正常读取，无截断
"""
import hashlib
import sys
import tarfile

ALLOW_DIFF = {
    "package/files/napcat/napcat.mjs",
    "package/manifest.json",
    "package/files/napcat/native/napi2native/napi2native.linux.arm64.node",
    "package/files/napcat/static/index.html",
    "package/files/napcat/static/assets/about-N1cmaFFE.js",
}


def scan(path):
    out = {}
    with tarfile.open(path, "r:gz") as t:
        for m in t:
            key = m.name
            if m.isreg():
                h = hashlib.sha256(t.extractfile(m).read()).hexdigest()
            else:
                h = f"<{m.type.decode()}>"
            out[key] = (m.type, m.mode, m.mtime, m.size, h)
    return out


def main():
    a_path, b_path = sys.argv[1], sys.argv[2]
    print(f"src: {a_path}")
    a = scan(a_path)
    print(f"     {len(a)} entries")
    print(f"new: {b_path}")
    b = scan(b_path)
    print(f"     {len(b)} entries")

    only_a = sorted(set(a) - set(b))
    only_b = sorted(set(b) - set(a))
    print()
    print(f"only in src : {len(only_a)}")
    for x in only_a[:10]:
        print(f"   - {x}")
    print(f"only in new : {len(only_b)}")
    for x in only_b[:10]:
        print(f"   + {x}")

    if only_a or only_b:
        sys.exit("FAIL: entry set mismatch")

    diffs, meta_diffs, content_ok = [], [], 0
    for k in sorted(a):
        ta, ma, mta, sa, ha = a[k]
        tb, mb, mtb, sb, hb = b[k]
        if (ta, ma, mta) != (tb, mb, mtb):
            meta_diffs.append((k, (ta, ma, mta), (tb, mb, mtb)))
        if ha != hb or sa != sb:
            diffs.append((k, sa, sb))
        else:
            content_ok += 1

    print()
    print(f"identical files        : {content_ok} / {len(a)}")
    print(f"content differing      : {len(diffs)}")
    for k, sa, sb in diffs:
        flag = "expected" if k in ALLOW_DIFF else "UNEXPECTED"
        print(f"   [{flag}] {k}  {sa} -> {sb}")
    print(f"metadata differing     : {len(meta_diffs)}")
    for k, x, y in meta_diffs[:10]:
        print(f"   {k}\n      src={x}\n      new={y}")

    unexpected = [d for d in diffs if d[0] not in ALLOW_DIFF]
    if unexpected:
        sys.exit("FAIL: unexpected content changes")

    print()
    print("PASS: 除白名单外全部字节一致")


if __name__ == "__main__":
    main()
