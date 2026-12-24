#!/usr/bin/env python3
"""dynsym.py - 列出 ELF 的 .dynsym 动态符号（.symtab 被 strip 时的救命途径）

用法:
  python dynsym.py <elf>                  # 全部符号
  python dynsym.py <elf> --grep send      # 名字含 send（不分大小写）
  python dynsym.py <elf> --defined        # 只看已定义的（st_shndx != SHN_UNDEF）
  python dynsym.py <elf> --at 0x1234      # 反查某地址落在哪个符号里
"""
import struct
import sys

STT = {0: "NOTYPE", 1: "OBJECT", 2: "FUNC", 3: "SECTION", 4: "FILE",
       5: "COMMON", 6: "TLS", 10: "IFUNC"}
SHN_UNDEF = 0


def parse_sections(f, end, head):
    e_shoff = struct.unpack_from(end + "Q", head, 0x28)[0]
    e_shentsize = struct.unpack_from(end + "H", head, 0x3A)[0]
    e_shnum = struct.unpack_from(end + "H", head, 0x3C)[0]
    e_shstrndx = struct.unpack_from(end + "H", head, 0x3E)[0]
    f.seek(e_shoff)
    raw = f.read(e_shentsize * e_shnum)
    secs = []
    for i in range(e_shnum):
        o = i * e_shentsize
        secs.append({
            "name_off": struct.unpack_from(end + "I", raw, o)[0],
            "type": struct.unpack_from(end + "I", raw, o + 4)[0],
            "flags": struct.unpack_from(end + "Q", raw, o + 8)[0],
            "addr": struct.unpack_from(end + "Q", raw, o + 0x10)[0],
            "off": struct.unpack_from(end + "Q", raw, o + 0x18)[0],
            "size": struct.unpack_from(end + "Q", raw, o + 0x20)[0],
            "link": struct.unpack_from(end + "I", raw, o + 0x28)[0],
            "name": "",
        })
    _, _, _, _, str_off, str_size, _, _ = (secs[e_shstrndx]["name_off"], 0, 0, 0,
                                           secs[e_shstrndx]["off"], secs[e_shstrndx]["size"], 0, 0)
    f.seek(str_off)
    strtab = f.read(str_size)
    for s in secs:
        no = s["name_off"]
        e = strtab.find(b"\x00", no)
        s["name"] = strtab[no:e].decode("ascii", "replace")
    return secs


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    path = sys.argv[1]
    f = open(path, "rb")
    head = f.read(64)
    if head[:4] != b"\x7fELF":
        raise SystemExit("not ELF")
    end = "<" if head[5] == 1 else ">"
    secs = parse_sections(f, end, head)

    def find(nm):
        for s in secs:
            if s["name"] == nm:
                return s
        return None

    ds = find(".dynsym")
    if not ds:
        raise SystemExit("no .dynsym")
    dstr = secs[ds["link"]]

    f.seek(dstr["off"])
    names = f.read(dstr["size"])
    f.seek(ds["off"])
    raw = f.read(ds["size"])
    n = ds["size"] // 24

    syms = []
    for i in range(n):
        o = i * 24
        st_name = struct.unpack_from(end + "I", raw, o)[0]
        st_info = raw[o + 4]
        st_shndx = struct.unpack_from(end + "H", raw, o + 6)[0]
        st_value = struct.unpack_from(end + "Q", raw, o + 8)[0]
        st_size = struct.unpack_from(end + "Q", raw, o + 16)[0]
        e = names.find(b"\x00", st_name)
        nm = names[st_name:e].decode("ascii", "replace") if st_name < len(names) else ""
        syms.append({
            "idx": i, "name": nm,
            "type": st_info & 0xF, "bind": st_info >> 4,
            "shndx": st_shndx, "value": st_value, "size": st_size,
        })

    if "--at" in sys.argv:
        idx = sys.argv.index("--at")
        addrs = [int(x, 16) if x.lower().startswith("0x") else int(x)
                 for x in sys.argv[idx + 1:]]
        for a in addrs:
            best = None
            for s in syms:
                if s["shndx"] == SHN_UNDEF or s["value"] == 0:
                    continue
                if s["value"] <= a < s["value"] + max(s["size"], 1):
                    if not best or s["size"] < best["size"]:
                        best = s
            if best:
                print("0x%X -> %s+0x%X (size=0x%X, type=%s)"
                      % (a, best["name"], a - best["value"], best["size"],
                         STT.get(best["type"], best["type"])))
            else:
                print("0x%X -> (无符号覆盖)" % a)
        return

    only_defined = "--defined" in sys.argv
    grep = None
    if "--grep" in sys.argv:
        grep = sys.argv[sys.argv.index("--grep") + 1].lower()

    shown = 0
    for s in syms:
        if s["idx"] == 0 and not s["name"]:
            continue
        if only_defined and s["shndx"] == SHN_UNDEF:
            continue
        if grep and grep not in s["name"].lower():
            continue
        print("  %-6d %-8s %-4s shndx=%-6d 0x%-10X size=%-8d %s"
              % (s["idx"], STT.get(s["type"], s["type"]),
                 {0: "LOC", 1: "GLO", 2: "WEA"}.get(s["bind"], s["bind"]),
                 s["shndx"], s["value"], s["size"], s["name"]))
        shown += 1
    print("\ntotal %d symbols, shown %d" % (len(syms), shown))


if __name__ == "__main__":
    main()
