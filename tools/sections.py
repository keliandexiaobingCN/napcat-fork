#!/usr/bin/env python3
"""sections.py - list ELF sections/symbols and report which one an offset hits.

Usage:
  python sections.py <elf>                       # list sections
  python sections.py <elf> --at 0x1234 [0x...]   # locate offsets
"""
import struct
import sys


def parse(path):
    f = open(path, "rb")
    head = f.read(64)
    if head[:4] != b"\x7fELF":
        raise SystemExit("not ELF")
    end = "<" if head[5] == 1 else ">"
    e_shoff = struct.unpack_from(end + "Q", head, 0x28)[0]
    e_shentsize = struct.unpack_from(end + "H", head, 0x3A)[0]
    e_shnum = struct.unpack_from(end + "H", head, 0x3C)[0]
    e_shstrndx = struct.unpack_from(end + "H", head, 0x3E)[0]
    f.seek(e_shoff)
    raw = f.read(e_shentsize * e_shnum)
    secs = []
    for i in range(e_shnum):
        o = i * e_shentsize
        name_off = struct.unpack_from(end + "I", raw, o)[0]
        s_type = struct.unpack_from(end + "I", raw, o + 4)[0]
        s_flags = struct.unpack_from(end + "Q", raw, o + 8)[0]
        s_addr = struct.unpack_from(end + "Q", raw, o + 0x10)[0]
        s_off = struct.unpack_from(end + "Q", raw, o + 0x18)[0]
        s_size = struct.unpack_from(end + "Q", raw, o + 0x20)[0]
        secs.append([name_off, s_type, s_flags, s_addr, s_off, s_size, ""])
    # section name table
    if e_shstrndx < len(secs):
        _, _, _, _, str_off, str_size, _ = secs[e_shstrndx]
        f.seek(str_off)
        strtab = f.read(str_size)
        for s in secs:
            no = s[0]
            e = strtab.find(b"\x00", no)
            s[6] = strtab[no:e].decode("ascii", "replace")
    return secs


FLAGS = [(0x1, "W"), (0x2, "A"), (0x4, "X")]


def fl(sf):
    return "".join(c for b, c in FLAGS if sf & b) or "-"


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    secs = parse(sys.argv[1])
    if "--at" in sys.argv:
        idx = sys.argv.index("--at")
        offs = [int(x, 16) if x.lower().startswith("0x") else int(x)
                for x in sys.argv[idx + 1:]]
        for off in offs:
            hit = None
            for (no, t, sf, addr, so, size, name) in secs:
                if t == 8:      # SHT_NOBITS has no file bytes
                    continue
                if so <= off < so + size:
                    hit = (name, fl(sf), so, size, off - so)
                    break
            if hit:
                print("0x%-9X -> section %-18s flags=%-4s filesz=0x%-8X delta=0x%X"
                      % (off, hit[0], hit[1], hit[3], hit[4]))
            else:
                print("0x%-9X -> (no file-backed section)" % off)
        return

    print("%-22s %-5s %-12s %-12s %s" % ("section", "flags", "fileoff", "size", "type"))
    for (no, t, sf, addr, so, size, name) in secs:
        if not name:
            continue
        print("  %-20s %-5s 0x%-10X 0x%-10X %d"
              % (name, fl(sf), so, size, t))


if __name__ == "__main__":
    main()