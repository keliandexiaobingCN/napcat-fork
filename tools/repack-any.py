#!/usr/bin/env python3
"""
把任意多个替换文件塞回离线整包，其余条目原样透传。

不落地解包：直接流式读原 tar.gz，逐条 addfile 到新 tar.gz，
元数据（mode/mtime/uid/gid/type）随原 member 一起复制，
只对指定条目替换 size 和 payload。

用法:
    python tools/repack-any.py <源包.tar.gz> <输出.tar.gz> \
        --replace <包内路径>=<本地文件> [--replace ...] \
        [--manifest-version v4.18.42-offline6]

示例:
    python tools/repack-any.py in.tar.gz out.tar.gz \
        --replace package/files/napcat/native/napi2native/napi2native.linux.arm64.node=/tmp/patched.node \
        --replace package/files/napcat/napcat.mjs=/tmp/napcat.mjs \
        --manifest-version v4.18.42-offline6
"""
import io
import json
import sys
import tarfile


def parse_args(argv):
    src = argv[1]
    dst = argv[2]
    replaces = {}
    new_ver = None
    i = 3
    while i < len(argv):
        a = argv[i]
        if a == "--replace":
            i += 1
            spec = argv[i]
            if "=" not in spec:
                sys.exit(f"refuse: --replace needs <member>=<file>, got {spec!r}")
            member, path = spec.rsplit("=", 1)
            if not member or not path:
                sys.exit(f"refuse: empty member or file in {spec!r}")
            if member in replaces:
                sys.exit(f"refuse: duplicate --replace for {member}")
            replaces[member] = path
        elif a == "--manifest-version":
            i += 1
            new_ver = argv[i]
        else:
            sys.exit(f"refuse: unknown argument {a!r}")
        i += 1
    if not replaces:
        sys.exit("refuse: at least one --replace is required")
    return src, dst, replaces, new_ver


def main():
    src, dst, replaces, new_ver = parse_args(sys.argv)

    payloads = {}
    for member, path in replaces.items():
        with open(path, "rb") as f:
            data = f.read()
        if not data:
            sys.exit(f"refuse: replacement for {member} is empty")
        payloads[member] = data

    MANIFEST = "package/manifest.json"
    done = set()
    manifest_replaced = False
    count = 0

    with tarfile.open(src, "r:gz") as tin, tarfile.open(dst, "w:gz", compresslevel=6) as tout:
        for m in tin:
            count += 1

            if m.name in payloads:
                if not m.isreg():
                    sys.exit(f"refuse: {m.name} is not a regular file")
                data = payloads[m.name]
                m.size = len(data)
                m.type = tarfile.REGTYPE
                m.linkname = ""
                tout.addfile(m, io.BytesIO(data))
                done.add(m.name)
                print(f"  replaced {m.name}: {len(data)} bytes")
                continue

            if m.name == MANIFEST and new_ver and m.isreg():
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

    missing = set(payloads) - done
    if missing:
        sys.exit(f"FAIL: not found in source package: {sorted(missing)}")

    print(f"  entries passed through : {count}")
    print(f"  manifest bumped        : {manifest_replaced}")


if __name__ == "__main__":
    main()
