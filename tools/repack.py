#!/usr/bin/env python3
"""
把替换后的 napcat.mjs 塞回离线整包，其余 874 个条目原样透传。

不落地解包：直接流式读原 tar.gz，逐条 addfile 到新 tar.gz，
元数据（mode/mtime/uid/gid/type）随原 member 一起复制，
只对目标文件替换 size 和 payload。

用法:
    python tools/repack.py <源包.tar.gz> <新napcat.mjs> <输出.tar.gz>
    python tools/repack.py ... --manifest-version v4.18.42-offline2
"""
import io
import sys
import tarfile

TARGET = "package/files/napcat/napcat.mjs"
MANIFEST = "package/manifest.json"


def main():
    src, new_mjs_path, dst = sys.argv[1], sys.argv[2], sys.argv[3]

    new_ver = None
    if "--manifest-version" in sys.argv:
        new_ver = sys.argv[sys.argv.index("--manifest-version") + 1]

    payload = open(new_mjs_path, "rb").read()
    # 硬性前提：替换文件必须是可解析的 JS，否则打出来的包一定跑不起来
    if not payload.lstrip()[:1]:
        sys.exit("refuse: replacement looks empty")

    replaced = False
    manifest_replaced = False
    count = 0

    with tarfile.open(src, "r:gz") as tin, tarfile.open(dst, "w:gz", compresslevel=6) as tout:
        for m in tin:
            count += 1

            if m.name == TARGET:
                if not m.isreg():
                    sys.exit(f"refuse: {TARGET} is not a regular file")
                m.size = len(payload)
                m.type = tarfile.REGTYPE
                m.linkname = ""
                tout.addfile(m, io.BytesIO(payload))
                replaced = True
                continue

            if m.name == MANIFEST and new_ver and m.isreg():
                import json
                data = json.loads(tin.extractfile(m).read().decode("utf-8"))
                old = data.get("version")
                data["version"] = new_ver
                blob = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                m.size = len(blob)
                tout.addfile(m, io.BytesIO(blob))
                manifest_replaced = True
                print(f"  manifest.version: {old} -> {new_ver}")
                continue

            if m.isreg():
                tout.addfile(m, tin.extractfile(m))
            else:
                # 目录/符号链接/硬链接：直接原样登记，不读内容
                tout.addfile(m)

    if not replaced:
        sys.exit(f"FAIL: {TARGET} not found in source package")

    print(f"  entries passed through : {count}")
    print(f"  napcat.mjs replaced    : {len(payload)} bytes")
    print(f"  manifest bumped        : {manifest_replaced}")


if __name__ == "__main__":
    main()
