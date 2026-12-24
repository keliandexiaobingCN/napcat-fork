#!/usr/bin/env python3
"""unpack-deb.py — 拆 ar 归档格式的 .deb（Windows 上没有 dpkg-deb 时用）

用法: python unpack-deb.py <file.deb> <outdir>
输出: control.tar.* / data.tar.* 到 outdir
"""
import os
import sys


def unpack(deb_path, outdir):
    os.makedirs(outdir, exist_ok=True)
    with open(deb_path, "rb") as f:
        magic = f.read(8)
        if magic != b"!<arch>\n":
            raise SystemExit("不是 ar 归档：magic=%r" % magic)
        n = 0
        while True:
            hdr = f.read(60)
            if len(hdr) < 60:
                break
            name = hdr[0:16].decode("ascii", "replace").strip()
            # GNU 长名格式 "//" 表我们不需要，deb 成员名都很短
            size_field = hdr[48:58].decode("ascii", "replace").strip()
            try:
                size = int(size_field)
            except ValueError:
                break
            name = name.rstrip("/")
            if not name or name in ("/", "//"):
                f.seek(size + (size & 1), 1)
                continue
            out = os.path.join(outdir, name)
            remain = size
            with open(out, "wb") as o:
                while remain > 0:
                    chunk = f.read(min(1 << 20, remain))
                    if not chunk:
                        break
                    o.write(chunk)
                    remain -= len(chunk)
            print("%-20s %12d bytes -> %s" % (name, size, out))
            n += 1
            f.seek(size & 1, 1)  # ar 成员按偶数字节对齐
        if n == 0:
            raise SystemExit("没有解析到任何成员")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    unpack(sys.argv[1], sys.argv[2])
