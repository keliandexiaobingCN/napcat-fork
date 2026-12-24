#!/usr/bin/env python3
"""func-extent.py - structural cross-check for a relocated offset.

Measures the distance from a candidate offset to the first RET instruction.
If old and new candidates really are the same function, the distances should be
in the same ballpark even when the body was edited slightly.

Usage:
  python func-extent.py <old.bin> <old_off> <new.bin> <new_off> [label]
"""
import struct
import sys

RET = 0xD65F03C0          # ret


def extent(buf, off, limit=1 << 20):
    end = min(len(buf), off + limit)
    p = off
    while p + 4 <= end:
        if struct.unpack_from("<I", buf, p)[0] == RET:
            return p + 4 - off
        p += 4
    return None


def main():
    if len(sys.argv) < 5:
        raise SystemExit(__doc__)
    op, np_ = sys.argv[1], sys.argv[3]
    oo = int(sys.argv[2], 16)
    no = int(sys.argv[4], 16)
    label = sys.argv[5] if len(sys.argv) > 5 else ""
    old = open(op, "rb").read()
    new = open(np_, "rb").read()
    a = extent(old, oo)
    b = extent(new, no)
    print("PAIR %-12s old extent=%s  new extent=%s"
          % (label, ("%d bytes" % a) if a else "none",
             ("%d bytes" % b) if b else "none"))
    if a and b:
        ratio = b / a
        verdict = "MATCH" if 0.5 <= ratio <= 2.0 else "SUSPICIOUS"
        print("             ratio %.2f  -> %s" % (ratio, verdict))


if __name__ == "__main__":
    main()