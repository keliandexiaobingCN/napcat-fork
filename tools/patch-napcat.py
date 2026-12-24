#!/usr/bin/env python3
"""patch-napcat.py - add a QQ build to NapCat's packet offset tables.

What it does
------------
NapCat keeps two literal tables mapping "<qq-version>-<arch>" to the file
offsets of QQ's packet send/recv entry points inside wrapper.node:

  * SG  / KK  -> PacketBackend        (InitSendPacket, hard-fails when missing)
  * QAe / O8  -> NativePacketClient   (MoeHoo initHook, warns when missing)

Both are plain object literals inside the bundled napcat.mjs, so adding a build
is a text insertion next to the previous build's entry. Existing entries are
never modified, and running twice is a no-op.

The rewrite is done on RAW BYTES on purpose: napcat.mjs is a 3 MB bundle full of
non-ASCII strings, and decoding/re-encoding it could silently normalise line
endings or mangling characters. Bytes are never reinterpreted.

Usage
-----
  python patch-napcat.py <napcat.mjs> [--out <file>]
        [--version 3.2.35-54395] [--arch arm64]
        [--p1-send 4AF347C] [--p1-recv 184D568]
        [--p2-send 842D18C] [--p2-recv 8430BCC]

Defaults are the values measured for QQ 3.2.35-54395 / arm64 against
NapCat v4.18.41.
"""
import argparse
import sys

# Last known build in the shipped tables; new entries go right after these.
ANCHORS = [
    ("SG",  b'"3.2.34-53644-arm64": { send: "4AABA5C", recv: "182C534" }'),
    ("QAe", b'"3.2.34-53644-arm64": { send: "83D1BD0", recv: "83D5610" }'),
]


def patch(raw, version, arch, p1s, p1r, p2s, p2r):
    key = ('"%s-%s"' % (version, arch)).encode()
    if key in raw:
        return raw, ["already present: %s" % key.decode()]

    changes = []
    vals = [("SG", p1s, p1r), ("QAe", p2s, p2r)]
    for (table, anchor), (t2, send, recv) in zip(ANCHORS, vals):
        assert table == t2
        if raw.count(anchor) != 1:
            raise SystemExit("anchor for %s not found exactly once (%d hits): %r"
                             % (table, raw.count(anchor), anchor))
        # anchor already ends with ' }' and is followed by "," + newline + 2 spaces
        new_line = ('"%s-%s": { send: "%s", recv: "%s" }'
                    % (version, arch, send, recv)).encode()
        raw = raw.replace(anchor, anchor + b",\n  " + new_line, 1)
        changes.append("%s += %s" % (table, new_line.decode()))
    return raw, changes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("napcat_mjs")
    ap.add_argument("--out", default=None)
    ap.add_argument("--version", default="3.2.35-54395")
    ap.add_argument("--arch", default="arm64")
    ap.add_argument("--p1-send", default="4AF347C")
    ap.add_argument("--p1-recv", default="184D568")
    ap.add_argument("--p2-send", default="842D18C")
    ap.add_argument("--p2-recv", default="8430BCC")
    a = ap.parse_args()

    raw = open(a.napcat_mjs, "rb").read()
    out, changes = patch(raw, a.version, a.arch,
                         a.p1_send, a.p1_recv, a.p2_send, a.p2_recv)
    dest = a.out or (a.napcat_mjs + ".patched")
    open(dest, "wb").write(out)

    print("in : %s  %d bytes" % (a.napcat_mjs, len(raw)))
    print("out: %s  %d bytes (+%d)" % (dest, len(out), len(out) - len(raw)))
    for c in changes:
        print("  " + c)

    key = ('"%s-%s"' % (a.version, a.arch)).encode()
    n = out.count(key)
    print("occurrences of %s: %d (expected 2)" % (key.decode(), n))
    if n != 2:
        print("WARNING: expected exactly 2", file=sys.stderr)
    # byte-for-byte check: removing what we inserted must give the original back
    restored = out
    for c in changes:
        entry = c.split("+= ")[1].encode()
        restored = restored.replace(entry + b",\n  ", b"", 1)
    print("round-trip identical to input: %s" % (restored == raw))


if __name__ == "__main__":
    main()
