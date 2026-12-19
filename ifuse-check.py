#!/usr/bin/env python3
"""
ifuse-check: find (and fix) files damaged by the ifuse concurrent-read bug.

The bug (libimobiledevice/ifuse#107) makes a copied file contain a chunk of
data from somewhere else in the same file. So a damaged copy has two places
with identical data: the real one and the misplaced one. In photos, videos and
other compressed files, a long identical run like that basically never happens
on its own, so it's a reliable sign of damage.

  check:   ifuse-check.py PATH...            (files or folders, recursive)
  repair:  ifuse-check.py --repair OUT COPY1 COPY2 [COPY3...]

One damaged copy can't be repaired, the overwritten data is gone. But the
damage lands in a different place each time, so two or more bad copies of the
same file can usually be merged back into the original.

Run it on the copies on your computer, not on an ifuse mount without -s
(reading through the buggy mount can corrupt what you're checking).
Exit code: 0 = nothing found, 1 = damage found / repair failed, 2 = usage error.
"""
import argparse
import hashlib
import os
import sys

PAGE = 4096
MIN_RUN = 32  # pages; 32 * 4 KiB = 128 KiB, the chunk size the bug moves
LOOSE = False  # --loose: also report runs that aren't 128 KiB aligned


def page_hashes(path):
    """Yield (index, digest or None) for every full page; None for pages that are one repeated byte."""
    with open(path, "rb") as f:
        i = 0
        while True:
            buf = f.read(PAGE * 256)
            if not buf:
                break
            for off in range(0, len(buf) - PAGE + 1, PAGE):
                p = buf[off:off + PAGE]
                if p.count(p[0]) == PAGE:  # zero padding etc. repeats legitimately
                    yield i, None
                else:
                    yield i, hashlib.blake2b(p, digest_size=16).digest()
                i += 1


def find_runs(path):
    """Return [(first_page, dup_of_page, length_in_pages)] for long runs of pages identical to an earlier part of the file."""
    seen = {}
    runs = []
    cur = None  # [start, delta, length]
    for i, h in page_hashes(path):
        j = seen.get(h) if h is not None else None
        if h is not None and j is None:
            seen[h] = i
        delta = i - j if j is not None else None
        if cur and delta == cur[1] and cur[0] + cur[2] == i:
            cur[2] += 1
            continue
        if cur and cur[2] >= MIN_RUN:
            runs.append((cur[0], cur[0] - cur[1], cur[2]))
        cur = [i, delta, 1] if delta is not None else None
    if cur and cur[2] >= MIN_RUN:
        runs.append((cur[0], cur[0] - cur[1], cur[2]))
    return runs


def bug_shaped(run):
    """The bug moves whole 128 KiB read requests, so both ends and the length are 128 KiB aligned."""
    a, b, n = run
    return LOOSE or (a % MIN_RUN == 0 and b % MIN_RUN == 0 and n % MIN_RUN == 0)


def kib(pages):
    return f"{pages * PAGE // 1024} KiB"


def check(paths, quiet):
    files = []
    for p in paths:
        if os.path.isdir(p):
            for root, _, names in os.walk(p):
                files += [os.path.join(root, n) for n in sorted(names)]
        else:
            files.append(p)
    damaged = 0
    checked = 0
    for f in files:
        try:
            if os.path.islink(f) or not os.path.isfile(f) or os.path.getsize(f) < 2 * MIN_RUN * PAGE:
                continue  # too small to be hit
            runs = [r for r in find_runs(f) if bug_shaped(r)]
        except OSError as e:
            print(f"ERROR    {f}: {e.strerror}", file=sys.stderr)
            continue
        checked += 1
        if runs:
            damaged += 1
            where = ", ".join(f"{kib(n)} at {a * PAGE} = {b * PAGE}" for a, b, n in runs)
            print(f"DAMAGED  {f}  ({where})")
        elif not quiet:
            print(f"ok       {f}")
    print(f"\n{checked} files checked, {damaged} look damaged.", file=sys.stderr)
    return 1 if damaged else 0


def repair(out, copies):
    sizes = {os.path.getsize(c) for c in copies}
    if len(sizes) != 1:
        sys.exit("copies have different sizes, they're not copies of the same file")
    size = sizes.pop()
    # pages that sit in a duplicated run (either end) are suspicious in that copy
    suspect = []
    for c in copies:
        s = set()
        for a, b, n in filter(bug_shaped, find_runs(c)):
            s.update(range(a, a + n))
            s.update(range(b, b + n))
        suspect.append(s)
    fs = [open(c, "rb") for c in copies]
    fixed = unresolved = 0
    with open(out, "wb") as o:
        i = 0
        while True:
            pages = [f.read(PAGE) for f in fs]
            if not pages[0]:
                break
            if all(p == pages[0] for p in pages):
                o.write(pages[0])
            else:
                # majority vote first, then prefer copies where this page isn't part of a duplicate run
                votes = {}
                for k, p in enumerate(pages):
                    votes.setdefault(p, []).append(k)
                best = max(votes.values(), key=len)
                if len(best) > len(copies) // 2:
                    pick = best[0]
                else:
                    clean = [k for k in range(len(copies)) if i not in suspect[k]]
                    if len({pages[k] for k in clean}) == 1:
                        pick = clean[0]
                    else:
                        pick = 0
                        unresolved += 1
                o.write(pages[pick])
                fixed += 1
            i += 1
    for f in fs:
        f.close()
    left = [r for r in find_runs(out) if bug_shaped(r)]
    print(f"{fixed} of {(size + PAGE - 1) // PAGE} pages differed between copies, {unresolved} unresolved.")
    if unresolved or left:
        print(f"repair FAILED: {out} still looks damaged. More copies would help.")
        return 1
    print(f"repaired: {out}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Find files damaged by the ifuse concurrent-read bug, or rebuild one from several bad copies.")
    ap.add_argument("paths", nargs="+", help="files or folders to check (with --repair: the bad copies)")
    ap.add_argument("-q", "--quiet", action="store_true", help="only print damaged files")
    ap.add_argument("--loose", action="store_true", help="also report duplicate runs that aren't 128 KiB aligned (more false alarms)")
    ap.add_argument("--repair", metavar="OUT", help="merge two or more bad copies of the same file into OUT")
    a = ap.parse_args()
    global LOOSE
    LOOSE = a.loose
    if a.repair:
        if len(a.paths) < 2:
            ap.error("--repair needs at least two copies")
        if os.path.exists(a.repair):
            ap.error(f"{a.repair} already exists")
        sys.exit(repair(a.repair, a.paths))
    sys.exit(check(a.paths, a.quiet))


if __name__ == "__main__":
    main()
