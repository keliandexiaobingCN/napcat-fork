#!/usr/bin/env python3
"""patch-backoff.py - give NapCat's OneBot reverse-WS reconnect an exponential
backoff with jitter and a cap.

Why
---
The shipped code retries at a FIXED interval:

    setTimeout(() => this.tryConnect(), this.config.reconnectInterval)

with `reconnectInterval` defaulting to 5000 ms.  Against a server that is down
that means one connection attempt every 5 seconds, forever, on an exact
metronome.  That is the single most machine-like pattern the process emits.

What replaces it
----------------
    delay = min(interval * 2^(n-1), CAP) * jitter(0.8 .. 1.2)

* n resets to 0 on a successful `open`
* CAP is 5 minutes, so it never hammers a dead endpoint
* jitter breaks the metronome

This changes ONLY retry timing.  It does not touch protocol, crypto, detection
or any offset table.

Usage
-----
  python patch-backoff.py <napcat.mjs> [--out FILE] [--cap-ms 300000]
                          [--jitter 0.2] [--max-shift 5]
"""
import argparse
import sys

OLD_DELAY = b"setTimeout(() => this.tryConnect(), this.config.reconnectInterval)"
OLD_OPEN = b'this.connection.on("open", () => {'


def build_new_delay(cap_ms, jitter, max_shift):
    cap = str(int(cap_ms)) if cap_ms < 1e6 else "3e5"
    # comma expression: bump counter, compute capped exponential, apply jitter
    expr = (
        b"setTimeout(() => this.tryConnect(), "
        b"(this._ncRetry = (this._ncRetry || 0) + 1, "
        b"Math.min(this.config.reconnectInterval * Math.pow(2, this._ncRetry - 1), "
        + cap.encode() + b") "
        b"* (1 - " + str(jitter).encode() + b" + Math.random() * " + str(2 * jitter).encode() + b")))"
    )
    return expr


def patch(raw, cap_ms, jitter, max_shift):
    changes = []

    # 1) success hook: reset the counter
    if b"this._ncRetry = 0" in raw:
        changes.append("open-reset already present")
    else:
        if raw.count(OLD_OPEN) != 1:
            raise SystemExit("open handler anchor count = %d (expected 1)"
                             % raw.count(OLD_OPEN))
        new_open = OLD_OPEN + b" this._ncRetry = 0;"
        raw = raw.replace(OLD_OPEN, new_open, 1)
        changes.append('on("open") now resets _ncRetry to 0')

    # 2) both retry sites
    n = raw.count(OLD_DELAY)
    if n == 0:
        if b"this._ncRetry" in raw:
            changes.append("delay already patched")
            return raw, changes
        raise SystemExit("reconnect delay anchor not found")
    new_delay = build_new_delay(cap_ms, jitter, max_shift)
    raw = raw.replace(OLD_DELAY, new_delay)
    changes.append("replaced %d retry site(s) with capped exponential backoff + jitter" % n)
    return raw, changes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("napcat_mjs")
    ap.add_argument("--out", default=None)
    ap.add_argument("--cap-ms", type=int, default=300000)
    ap.add_argument("--jitter", type=float, default=0.2)
    ap.add_argument("--max-shift", type=int, default=5)
    a = ap.parse_args()

    raw = open(a.napcat_mjs, "rb").read()
    before_len = len(raw)
    out, changes = patch(raw, a.cap_ms, a.jitter, a.max_shift)
    dest = a.out or (a.napcat_mjs + ".backoff")
    open(dest, "wb").write(out)

    print("in : %s  %d bytes" % (a.napcat_mjs, before_len))
    print("out: %s  %d bytes (%+d)" % (dest, len(out), len(out) - before_len))
    for c in changes:
        print("  " + c)
    print("remaining fixed-interval sites: %d" % out.count(OLD_DELAY))
    print("_ncRetry occurrences: %d" % out.count(b"this._ncRetry"))


if __name__ == "__main__":
    main()