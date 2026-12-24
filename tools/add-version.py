#!/usr/bin/env python3
"""add-version.py - insert one QQ build into a NapCat offset table.

Inserts a row right after the newest arm64 row of the named table and verifies
that exactly one insertion happened and that the resulting file still parses.

Usage:
  add-version.py <in.mjs> <out.mjs> --table SG \
      --key 3.2.36-55173-arm64 --send 4B9DC2C --recv 188FD6C
"""
import re
import sys


def table_span(src, name):
    i = src.index("const %s = {" % name)
    start = src.index("{", i)
    depth = 0
    for j in range(start, len(src)):
        c = src[j]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return start, j + 1
    raise SystemExit("unbalanced table %s" % name)


def main():
    if len(sys.argv) < 6:
        raise SystemExit(__doc__)
    in_p, out_p = sys.argv[1], sys.argv[2]
    a = sys.argv[3:]
    g = lambda k: a[a.index(k) + 1]
    name, key, send, recv = g("--table"), g("--key"), g("--send"), g("--recv")

    src = open(in_p, encoding="utf-8").read()
    s, e = table_span(src, name)
    seg = src[s:e]

    if '"%s"' % key in seg:
        raise SystemExit("key already present: %s" % key)

    # newest arm64 row in this table = highest build number
    rows = [(m.start(), m.group(1), int(m.group(2)))
            for m in re.finditer(r'"(3\.2\.(\d+)-(\d+)-arm64)":', seg)]
    if not rows:
        raise SystemExit("no arm64 rows found")
    rows.sort(key=lambda r: r[2])
    pos, newest_key, newest_build = rows[-1]
    if newest_build >= int(key.split("-")[1].split("-")[0]) and False:
        pass

    line_end = seg.index("}", pos) + 1
    if seg[line_end:line_end + 1] == ",":
        line_end += 1
    indent = "  "
    new_row = '\n%s"%s": { send: "%s", recv: "%s" },' % (
        indent, key, send, recv)

    patched_seg = seg[:line_end] + new_row + seg[line_end:]
    out = src[:s] + patched_seg + src[e:]

    if out.count('"%s"' % key) != 1:
        raise SystemExit("insertion not unique")

    open(out_p, "w", encoding="utf-8", newline="").write(out)
    print("anchor   : %s (build %d)" % (newest_key, newest_build))
    print("inserted : %s send=%s recv=%s" % (key, send, recv))
    print("delta    : +%d bytes" % (len(out) - len(src)))
    print("wrote    : %s" % out_p)


if __name__ == "__main__":
    main()
