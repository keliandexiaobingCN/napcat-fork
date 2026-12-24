#!/usr/bin/env python3
"""verify-candidate.py - score a candidate relocation between two AArch64 builds.

Compares two equal-address-in-each-file windows word by word.  PC-relative
instructions are wildcards (their deltas move with the link).  Also reports the
best-aligned match-rate within a search radius, so a candidate that is merely
close but wrong shows up as a low score while the true site still peaks.

Usage:
  verify-candidate.py <old.bin> <new.bin> <old_off> <new_off> [--words 96]
                      [--radius 0x1000] [--dump 12]
"""
import struct
import sys

PR_MASKS = [
    (0xFC000000, 0x94000000),  # BL
    (0xFC000000, 0x14000000),  # B
    (0xFF000010, 0x54000000),  # B.cond
    (0x7E000000, 0x34000000),  # CBZ/CBNZ
    (0x7E000000, 0x36000000),  # TBZ/TBNZ
    (0x9F000000, 0x10000000),  # ADR
    (0x9F000000, 0x90000000),  # ADRP
    (0x3B000000, 0x18000000),  # LDR literal
    (0x3B000000, 0x98000000),  # LDRSW literal
    (0xFF000000, 0xD8000000),  # PRFM literal
]


def is_pr(w):
    return any((w & m) == v for m, v in PR_MASKS)


def word(buf, off):
    if off < 0 or off + 4 > len(buf):
        return None
    return struct.unpack_from("<I", buf, off)[0]


def compare(old, new, o0, n0, words):
    same = fixed = 0
    rows = []
    for i in range(words):
        ow = word(old, o0 + 4 * i)
        nw = word(new, n0 + 4 * i)
        if ow is None or nw is None:
            rows.append((i, None, None, "oob"))
            continue
        if ow in (0, 0xFFFFFFFF) or nw in (0, 0xFFFFFFFF) or is_pr(ow) or is_pr(nw):
            rows.append((i, ow, nw, "wild"))
            continue
        fixed += 1
        ok = ow == nw
        if ok:
            same += 1
        rows.append((i, ow, nw, "ok" if ok else "MISMATCH"))
    return same, fixed, rows


def best_shift(old, new, o0, n0, words, radius):
    best = (0, 0.0, 0)
    step = 4
    for d in range(-radius, radius + 1, step):
        s, f, _ = compare(old, new, o0, n0 + d, words)
        r = s / f if f else 0.0
        if r > best[1]:
            best = (d, r, s)
    return best


def main():
    if len(sys.argv) < 5:
        raise SystemExit(__doc__)
    old_p, new_p = sys.argv[1], sys.argv[2]
    o0 = int(sys.argv[3], 16)
    n0 = int(sys.argv[4], 16)
    words = 96
    radius = 0x1000
    dump = 12
    a = sys.argv[5:]
    if "--words" in a:
        words = int(a[a.index("--words") + 1])
    if "--radius" in a:
        radius = int(a[a.index("--radius") + 1], 16)
    if "--dump" in a:
        dump = int(a[a.index("--dump") + 1])

    old = open(old_p, "rb").read()
    new = open(new_p, "rb").read()

    print("old 0x%X / new 0x%X  words=%d radius=0x%X" % (o0, n0, words, radius))
    same, fixed, rows = compare(old, new, o0, n0, words)
    print("aligned-as-is : %d/%d fixed words match (%.1f%%)"
          % (same, fixed, 100.0 * same / fixed if fixed else 0))
    d, r, s = best_shift(old, new, o0, n0, words, radius)
    print("best shift    : %+d bytes  -> %d fixed match (%.1f%%)"
          % (d, s, r * 100))

    mism = [x for x in rows if x[3] == "MISMATCH"]
    print("mismatches at aligned base: %d" % len(mism))
    for i, ow, nw, _ in mism[:dump]:
        print("   [+0x%03X] old %08X  new %08X" % (4 * i, ow, nw))

    print("\n--- first %d decoded words (old | new) ---" % dump)
    for i, ow, nw, tag in rows[:dump]:
        print("  +0x%03X  %08X  %08X  %s"
              % (4 * i, ow if ow is not None else 0,
                 nw if nw is not None else 0, tag))


if __name__ == "__main__":
    main()
