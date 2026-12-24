#!/usr/bin/env python3
"""a64check.py - is this region plausibly AArch64 machine code?

A cheap decoder-independent test.  Real compiled code has a very low rate of
"unallocated" top-level encodings; data blobs and compressed streams have a high
rate.  We sample a window and count words whose bits[28:25] pattern is one of the
reserved/unallocated A64 groups.

Usage: python a64check.py <binary> <offset> [offset ...]
"""
import struct
import sys


def verdict(buf, off, span=1024):
    lo = max(0, off)
    hi = min(len(buf), off + span)
    words = [struct.unpack_from("<I", buf, p)[0] for p in range(lo, hi - 3, 4)]
    if not words:
        return None
    # A64: bits 31..25 identify the group.  0b0000000/0b0000001 = reserved,
    # 0b1111110 = reserved (well, 0xFC.. is SVE/reserved), 0b1111111 unallocated.
    bad = 0
    zero = 0
    for w in words:
        top7 = (w >> 25) & 0x7F
        if top7 in (0x00, 0x01, 0x7E, 0x7F):
            bad += 1
        if w in (0, 0xFFFFFFFF):
            zero += 1
    n = len(words)
    return n, bad, zero, bad / n, zero / n


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    path = sys.argv[1]
    buf = open(path, "rb").read()
    print("%s (%d bytes)" % (path.split("/")[-1], len(buf)))
    print("  %-12s %6s %8s %8s %9s %9s  %s"
          % ("offset", "words", "reserved", "all-0/FF", "res%", "zero%", "verdict"))
    for a in sys.argv[2:]:
        off = int(a, 16) if a.lower().startswith("0x") else int(a)
        r = verdict(buf, off)
        if r is None:
            print("  0x%-10X  (out of range)" % off)
            continue
        n, bad, zero, br, zr = r
        code = "CODE-LIKE" if br < 0.02 and zr < 0.3 else (
            "DATA-LIKE" if br > 0.10 or zr > 0.6 else "ambiguous")
        print("  0x%-10X %6d %8d %8d %8.2f%% %8.2f%%  %s"
              % (off, n, bad, zero, br * 100, zr * 100, code))


if __name__ == "__main__":
    main()