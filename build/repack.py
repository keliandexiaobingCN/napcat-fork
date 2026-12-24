#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用仓库里的 napcat/ 重新打包 payload (.tar.gz)。

用法:
    python build/repack.py <base_payload.tar.gz> [outdir]

base_payload 提供 native/、debs/ 等大文件与依赖；脚本把仓库 napcat/ 覆盖进去。
"""
import hashlib, io, json, os, re, sys, tarfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAPCAT_DIR = os.path.join(REPO, 'napcat')
PREFIX = 'package/files/napcat/'


def read_tree(root):
    out = {}
    for dirpath, _, files in os.walk(root):
        for f in files:
            p = os.path.join(dirpath, f)
            rel = os.path.relpath(p, root).replace(os.sep, '/')
            out[rel] = open(p, 'rb').read()
    return out


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    base_payload = sys.argv[1]
    outdir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(REPO, 'dist')
    os.makedirs(outdir, exist_ok=True)

    napcat = read_tree(NAPCAT_DIR)
    ver = '4.18.52'
    m = re.search(r'NapCatVersion:\s*"v?([0-9.]+)"', napcat.get('napcat.mjs', b'').decode('utf-8', 'ignore'))
    if m:
        ver = m.group(1)

    out_payload = os.path.join(outdir, f'napcat-{ver}-arm64.tar.gz')
    with tarfile.open(base_payload, 'r:gz') as src, tarfile.open(out_payload, 'w:gz', compresslevel=1) as dst:
        seen = set()
        for tm in src.getmembers():
            if tm.name.startswith(PREFIX) and tm.isfile():
                rel = tm.name[len(PREFIX):]
                if rel in napcat:
                    data = napcat[rel]; seen.add(rel)
                    ti = tarfile.TarInfo(tm.name); ti.size = len(data); ti.mode = tm.mode
                    ti.uid = ti.gid = 0; ti.uname = ti.gname = 'root'; ti.mtime = tm.mtime
                    dst.addfile(ti, io.BytesIO(data))
                    continue
            if tm.isfile():
                dst.addfile(tm, src.extractfile(tm))
            else:
                dst.addfile(tm)
        for rel, data in sorted(napcat.items()):
            if rel in seen:
                continue
            name = PREFIX + rel
            ti = tarfile.TarInfo(name); ti.size = len(data); ti.mode = 0o644
            ti.uid = ti.gid = 0; ti.uname = ti.gname = 'root'
            dst.addfile(ti, io.BytesIO(data))
    print('payload:', out_payload, os.path.getsize(out_payload))
    print('md5:', hashlib.md5(open(out_payload, 'rb').read()).hexdigest())


if __name__ == '__main__':
    main()
