#!/usr/bin/env python3
"""crypto-check.py - corroborate that a relocated offset still lands on a
packet-crypto function.

ARM64 has dedicated AES instructions (AESE / AESD / AESMC / AESIMC).  Packet
encryption code uses them heavily; ordinary application code almost never does.
So counting them in a window around a candidate offset is an independent check
that does not rely on the byte-similarity search at all.

Usage:
  python crypto-check.py <binary> <offset> [offset ...]
  python crypto-check.py <a.bin> <offA> -- <b.bin> <offB>     # compare two
"""
import struct
import sys

# instruction masks for the AES family
AES = [
    ("AESE",   0xFFFFFC00, 0x4E284800),
    ("AESD",   0xFFFFFC00, 0x4E285800),
    ("AESMC",  0xFFFFFC00, 0x4E286800),
    ("AESIMC", 0xFFFFFC00, 0x4E287800),
    # SHA-256 round instructions, also crypto-specific
    ("SHA256H",  0xFFE0FC00, 0x5E000000),
    ("SHA256H2", 0xFFE0FC00, 0x5E004000),
    ("SHA1C",    0xFFE0FC00, 0x5E000000),
]

SPAN_BACK = 0x1000
SPAN_FWD = 0x4000


def count(buf, off):
    lo = max(0, off - SPAN_BACK)
    hi = min(len(buf), off + SPAN_FWD)
    hits = {}
    total = 0
    for p in range(lo, hi - 3, 4):
        w = struct.unpack_from("<I", buf, p)[0]
        for name, mask, val in AES:
            if (w & mask) == val:
                hits[name] = hits.get(name, 0) + 1
                total += 1
                break
    return total, hits


def report(path, off):
    buf = open(path, "rb").read()
    if off >= len(buf):
        print("  offset 0x%X beyond EOF (%d)" % (off, len(buf)))
        return
    total, hits = count(buf, off)
    window = (min(len(buf), off + SPAN_FWD) - max(0, off - SPAN_BACK)) // 4
    print("  %-48s off=0x%-9X  AES/crypto instrs: %4d / %d words  %s"
          % (path.split("/")[-1], off, total, window,
             ", ".join("%s=%d" % kv for kv in sorted(hits.items())) or "-"))


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    if "--" in sys.argv:
        i = sys.argv.index("--")
        left, right = sys.argv[1:i], sys.argv[i + 1:]
        print("A:")
        for o in left[1:]:
            report(left[0], int(o, 16) if o.lower().startswith("0x") else int(o))
        print("B:")
        for o in right[1:]:
            report(right[0], int(o, 16) if o.lower().startswith("0x") else int(o))
    else:
        path = sys.argv[1]
        for o in sys.argv[2:]:
            report(path, int(o, 16) if o.lower().startswith("0x") else int(o))


if __name__ == "__main__":
    main()